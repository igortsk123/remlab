import { beforeAll, describe, expect, it } from "vitest";
import { sql, type SQL } from "drizzle-orm";

// Транзакции /lab/mesh-check на НАСТОЯЩЕМ Postgres (T-20261112-118, Codex 12.11 просил integration). В обычном прогоне пропускается:
// у тестов проекта нет БД. Запуск: поднять пустой pg, применить `tools/apply-db-init.sh`, затем
//   MESH_CHECK_PG_URL=postgres://… pnpm vitest run tests/unit/mesh-check-db.test.ts
const url = process.env.MESH_CHECK_PG_URL;

describe.skipIf(!url)("mesh-check: журнал и состояние в Postgres", () => {
  let m: typeof import("@/lib/mesh-audit/repo-marks");
  let n: typeof import("@/lib/mesh-audit/repo-notes");
  let items: typeof import("@/lib/mesh-audit/repo-items");
  let d: ReturnType<typeof import("@/lib/db").db>;
  let id = 0;
  const one = async <T,>(q: SQL): Promise<T> => ((await d.execute(q)) as unknown as T[])[0]!;
  const press = (p: "ok" | "bad", expected: "ok" | "bad" | null, k: string, gk = "g1") =>
    m.pressMark({ itemId: id, generationKey: gk, press: p, expected, reviewer: "Аня", idemKey: `${k}-${Date.now()}` });

  beforeAll(async () => {
    process.env.DATABASE_URL = url;
    d = (await import("@/lib/db")).db();
    m = await import("@/lib/mesh-audit/repo-marks");
    n = await import("@/lib/mesh-audit/repo-notes");
    items = await import("@/lib/mesh-audit/repo-items");
    const sku = `t118:${Date.now()}`;
    await items.upsertItems([{ sku, generationKey: "g1", role: "диван", modelPath: "x/model.glb" }]);
    id = (await one<{ id: number }>(sql`select id from mesh_audit_items where sku = ${sku}`)).id;
  });

  it("«ок», повтор снимает; тот же idem_key — одна строка журнала", async () => {
    expect((await press("ok", null, "a")).body).toMatchObject({ item: { mark: "ok", markBy: "Аня" } });
    expect((await press("ok", "ok", "b")).body).toMatchObject({ item: { mark: null } });
    const k = { itemId: id, generationKey: "g1", press: "ok" as const, expected: null, reviewer: "Аня", idemKey: `dup-${Date.now()}` };
    await m.pressMark(k);
    expect((await m.pressMark({ ...k, expected: "ok" })).body).toMatchObject({ duplicate: true });
    expect(await one(sql`select count(*)::int as c from mesh_audit_marks where idem_key = ${k.idemKey}`)).toEqual({ c: 1 });
  });

  it("комментарий: новая версия применяется, старая и повтор op_id — только журнал", async () => {
    const base = { itemId: id, generationKey: "g1", editorId: "ed-1", reviewer: "Аня" };
    expect((await n.saveNote({ ...base, body: " ножки пропали ", seq: 2000, opId: `o1-${id}` })).body).toMatchObject({ applied: true });
    expect((await n.saveNote({ ...base, body: "старое", seq: 1999, opId: `o0-${id}` })).body).toMatchObject({ applied: false, reason: "older" });
    expect((await n.saveNote({ ...base, body: " ножки пропали ", seq: 2000, opId: `o1-${id}` })).body).toMatchObject({ duplicate: true });
    expect(await one(sql`select note, note_seq::int as s from mesh_audit_items where id = ${id}`)).toEqual({ note: " ножки пропали ", s: 2000 });
  });

  it("«брак» — решение с именем и текстом; повтор — отмена решения, строка отмены остаётся", async () => {
    const r = await press("bad", "ok", "c");
    expect(r.http).toBe(200);
    expect(r.body).toMatchObject({ item: { mark: "bad", status: "redo_requested", manualAttempts: 1 } });
    expect(await one(sql`select reviewer, comment from mesh_audit_decisions where item_id = ${id}`)).toEqual({ reviewer: "Аня", comment: "ножки пропали" });
    expect((await press("bad", "bad", "d")).body).toMatchObject({ item: { mark: null, status: "open", manualAttempts: 0 } });
    expect(await one(sql`select count(*)::int as c from mesh_audit_cancellations where item_id = ${id}`)).toEqual({ c: 1 });
  });

  it("переделка уже в волне: снятие «брака» снимает отметку, очередь не трогает", async () => {
    await press("bad", null, "e");
    await d.execute(sql`update mesh_audit_items set status = 'redo_queued' where id = ${id}`);
    const r = await press("bad", "bad", "f");
    expect(r.body).toMatchObject({ reason: "release_requested", item: { mark: null, status: "redo_queued" } });
  });

  it("старая вкладка и чужая вкладка — 409, но нажатие в журнале (applied=false)", async () => {
    expect((await press("ok", null, "g", "g0")).body).toMatchObject({ code: "stale" });
    expect((await press("ok", "ok", "h")).body).toMatchObject({ code: "state_conflict" });
    expect(await one(sql`select count(*)::int as c from mesh_audit_marks where item_id = ${id} and not applied`)).toEqual({ c: 2 });
  });

  it("новое поколение — карточка снова «не проверена», журналы и карточка с отметками не снимаются", async () => {
    await press("ok", null, "i");
    const { sku } = await one<{ sku: string }>(sql`select sku from mesh_audit_items where id = ${id}`);
    await items.upsertItems([{ sku, generationKey: "g2", role: "диван", modelPath: "x/model.glb" }]);
    expect(await one(sql`select mark, note, note_seq from mesh_audit_items where id = ${id}`)).toEqual({ mark: null, note: null, note_seq: null });
    expect(await items.retireItems([sku])).toBe(0);
  });

  // Z177-n59и: «Проверен» / «Не брак», журнал для DEV, ACK «cancelled» (брак снят, пока переделка в очереди).
  describe("итог владельца: проверен / не брак / отмена в очереди", () => {
    let id2 = 0;
    let sku2 = "";
    const press2 = (p: "ok" | "bad", expected: "ok" | "bad" | null, k: string) =>
      m.pressMark({ itemId: id2, generationKey: "g1", press: p, expected, reviewer: "Аня", idemKey: `${k}-${Date.now()}-${Math.random()}` });
    const state = () => one<{ mark: string | null; mark_was_bad: boolean; status: string; manual_attempts: number; rework_status: string | null }>(
      sql`select mark, mark_was_bad, status, manual_attempts, rework_status from mesh_audit_items where id = ${id2}`);

    beforeAll(async () => {
      sku2 = `t259:${Date.now()}`;
      await items.upsertItems([{ sku: sku2, generationKey: "g1", role: "стул", modelPath: "y/model.glb" }]);
      id2 = (await one<{ id: number }>(sql`select id from mesh_audit_items where sku = ${sku2}`)).id;
    });

    it("«ок» с нуля — проверен, бита нет; в журнале для DEV wasBad=false", async () => {
      await press2("ok", null, "p1");
      expect(await state()).toMatchObject({ mark: "ok", mark_was_bad: false });
      const last = (await m.listMarks(0, 100000)).filter((x) => x.sku === sku2).at(-1)!;
      expect(last).toMatchObject({ mark: "ok", wasBad: false, reason: null });
    });

    it("брак → «ок» (до очереди): «Не брак», решение отменено, wasBad=true в журнале", async () => {
      await press2("ok", "ok", "p2");   // снять «ок»
      await press2("bad", null, "p3");
      expect(await state()).toMatchObject({ mark: "bad", mark_was_bad: true, status: "redo_requested", manual_attempts: 1 });
      await press2("ok", "bad", "p4");
      expect(await state()).toMatchObject({ mark: "ok", mark_was_bad: true, status: "open", manual_attempts: 0 });
      expect((await m.listMarks(0, 100000)).filter((x) => x.sku === sku2).at(-1)).toMatchObject({ mark: "ok", wasBad: true });
    });

    it("журнал для DEV: только применённые, по возрастанию id, курсор after_id", async () => {
      const all = (await m.listMarks(0, 100000)).filter((x) => x.sku === sku2);
      expect(all.length).toBeGreaterThanOrEqual(4);
      expect(all.map((x) => x.id)).toEqual([...all.map((x) => x.id)].sort((a, b) => a - b));
      expect((await m.listMarks(all.at(-1)!.id, 100)).filter((x) => x.sku === sku2)).toEqual([]);
    });

    it("брак снят, пока переделка в очереди: reason release_requested; ACK cancelled возвращает карточку в open и попытку", async () => {
      await press2("ok", "ok", "p5");   // снять «ок»
      await press2("bad", null, "p6");
      await d.execute(sql`update mesh_audit_items set status = 'redo_queued' where id = ${id2}`);
      const r = await press2("ok", "bad", "p7");
      expect(r.body).toMatchObject({ reason: "release_requested", item: { mark: "ok", status: "redo_queued", reviewState: "brak" } });   // пока конвейер не подтвердил — «брак»
      expect(await items.applyAcks([{ sku: sku2, reworkStatus: "cancelled" }])).toBe(1);
      expect(await state()).toMatchObject({ status: "open", manual_attempts: 0, rework_status: "cancelled", mark: "ok", mark_was_bad: true });
      expect(await one(sql`select count(*)::int as c from mesh_audit_decisions where item_id = ${id2}`)).toEqual({ c: 0 });
      expect(await one(sql`select count(*)::int as c from mesh_audit_cancellations where item_id = ${id2}`)).toMatchObject({ c: expect.any(Number) });
      expect(await items.applyAcks([{ sku: sku2, reworkStatus: "cancelled" }])).toBe(0);   // повтор ACK ничего не меняет
    });

    it("после отмены в очереди новое «Брак» не упирается в уникальность попытки", async () => {
      await press2("ok", "ok", "p8");
      expect((await press2("bad", null, "p9")).http).toBe(200);
      expect(await state()).toMatchObject({ status: "redo_requested", manual_attempts: 1 });
    });

    it("новое поколение сбрасывает и бит «был брак»", async () => {
      await items.upsertItems([{ sku: sku2, generationKey: "g9", role: "стул", modelPath: "y/model.glb" }]);
      expect(await state()).toMatchObject({ mark: null, mark_was_bad: false, status: "open" });
    });
  });
});
