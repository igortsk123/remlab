import { beforeAll, describe, expect, it } from "vitest";
import { sql, type SQL } from "drizzle-orm";

// Z177-n59з/и/n99: адаптер отметок Каталога → приёмка мешей (`pressMark`) на НАСТОЯЩЕМ Postgres (схема db/init, вкл. 105). В обычном прогоне пропускается:
//   TEST_DATABASE_URL=postgres://… pnpm vitest run tests/unit/z177-n59z-otmetka-mesh-db.test.ts
// Проверено: «Проверен» = ok, «Брак» = bad (переделка; ok → bad одним нажатием), «Не брак» = ok после bad, повтор клика, откат, снятие брака в очереди (release_requested → ACK cancelled),
// повторный «Брак» в окне ожидания (ACK cancelled заводит НОВОЕ решение, а не оставляет bad без переделки), «замена» после двух переделок, защита «модель обновилась» (gk), лимит, магазины.
const url = process.env.TEST_DATABASE_URL;

describe.skipIf(!url)("отметки Каталога → mesh-audit (Postgres)", () => {
  let st: typeof import("@/lib/admin/magaziny/proverka-store-mesh");
  let items: typeof import("@/lib/mesh-audit/repo-items");
  let d: ReturnType<typeof import("@/lib/db").db>;
  const mid = 800000 + (Date.now() % 100000);
  const eid = `e${Date.now()}`;
  const sku = `${mid}:${eid}`;
  const KTO = "+7 900 ***-**-33";
  let gk = "g1";   // ключ модели, которую «видит экран»
  const one = async <T,>(q: SQL): Promise<T> => ((await d.execute(q)) as unknown as T[])[0]!;
  const item = () => one<{ id: number; status: string; manual_attempts: number; generation_key: string; mark: string | null; mark_was_bad: boolean; mark_by: string | null; rework_status: string | null }>(
    sql`select id, status, manual_attempts, generation_key, mark, mark_was_bad, mark_by, rework_status from mesh_audit_items where sku = ${sku}`);
  const registrar = async (g: string) => { gk = g; await items.upsertItems([{ sku, generationKey: g, role: "диван", modelPath: "x/model.glb" }]); };
  const itog = async () => (await st.meshStore.chitat(mid))?.get(`${mid}_${eid}`);
  const count = async (table: string) => (await one<{ c: number }>(sql.raw(`select count(*)::int as c from ${table} where sku = '${sku}'`))).c;
  const countGk = async (table: string) => (await one<{ c: number }>(sql.raw(`select count(*)::int as c from ${table} where sku = '${sku}' and generation_key = '${gk}'`))).c;

  beforeAll(async () => {
    process.env.DATABASE_URL = url;
    d = (await import("@/lib/db")).db();
    st = await import("@/lib/admin/magaziny/proverka-store-mesh");
    items = await import("@/lib/mesh-audit/repo-items");
    await registrar("g1");
  });

  it("до отметки: запись «ждёт проверки» с ключом модели — экран получает gk вместе с карточкой", async () => {
    expect(await itog()).toMatchObject({ status: "ozhidaet", itog: "ozhidaet", gk: "g1" });
  });

  it("«Проверен» — отметка ok без решения; чтение «проверен» с «кто»; повтор клика — povtor", async () => {
    expect(await st.meshStore.proveren(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "proveren", gk: "g1" });
    expect(await item()).toMatchObject({ mark: "ok", mark_was_bad: false, mark_by: KTO, status: "open" });
    expect(await count("mesh_audit_decisions")).toBe(0);
    expect(await itog()).toMatchObject({ status: "proveren", itog: "proveren", kto: KTO });
    expect(await st.meshStore.proveren(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "proveren", povtor: true });
  });

  it("«Брак» поверх «Проверен» — ОДНО нажатие bad (не два): решение переделки, попытка 1; повтор — одна запись", async () => {
    const было = await count("mesh_audit_marks");
    expect(await st.meshStore.brak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "brak" });
    expect(await count("mesh_audit_marks")).toBe(было + 1);
    expect(await item()).toMatchObject({ mark: "bad", mark_was_bad: true, status: "redo_requested", manual_attempts: 1 });
    expect(await one(sql`select verdict, reviewer from mesh_audit_decisions where sku = ${sku}`)).toEqual({ verdict: "redo", reviewer: KTO });
    expect(await itog()).toMatchObject({ status: "brak", itog: "brak", kto: KTO });
    expect(await st.meshStore.brak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "brak", povtor: true });
    expect(await count("mesh_audit_decisions")).toBe(1);
  });

  it("«Проверен» при браке — 409 brak_stoit, сначала «Не брак»", async () => {
    expect(await st.meshStore.proveren(mid, eid, KTO, gk)).toMatchObject({ ok: false, http: 409, code: "brak_stoit" });
  });

  it("модель обновилась между показом и кликом: gk экрана ≠ базы → 409 stale, ничего не записано (ни один из трёх ходов)", async () => {
    const было = await count("mesh_audit_marks");
    for (const f of [st.meshStore.proveren, st.meshStore.brak, st.meshStore.neBrak]) expect(await f(mid, eid, KTO, "g-старый")).toMatchObject({ ok: false, http: 409, code: "stale", error: "модель обновилась, обновите страницу" });
    expect(await count("mesh_audit_marks")).toBe(было);
    expect(await item()).toMatchObject({ mark: "bad", status: "redo_requested" });
  });

  it("гонка: модель пересобрали сразу после чтения карточки, клик со старым ключом не ложится на новый меш", async () => {
    // экран прочитал gk "g1"; DEV прислал новое поколение "g1b" (сбрасывает отметку и итог)
    const старый = gk;
    await registrar("g1b");
    expect(await st.meshStore.proveren(mid, eid, KTO, старый)).toMatchObject({ ok: false, code: "stale" });
    expect(await item()).toMatchObject({ mark: null, generation_key: "g1b" });
    expect(await itog()).toMatchObject({ itog: "ozhidaet", gk: "g1b" });
    await registrar("g1");   // вернуть поколение для следующих проверок
    await d.execute(sql`delete from mesh_audit_decisions where sku = ${sku}`);
    await d.execute(sql`update mesh_audit_items set status = 'redo_requested', manual_attempts = 1, mark = 'bad', mark_was_bad = true where sku = ${sku}`);
  });

  it("«Не брак» — откат: решение удалено, факт отмены остаётся, карточка open, попытка возвращена; итог «не брак»", async () => {
    await d.execute(sql`insert into mesh_audit_decisions (item_id, sku, generation_key, verdict, manual_attempt_no, idem_key) select id, sku, generation_key, 'redo', 1, 'seed-1' from mesh_audit_items where sku = ${sku}`);
    expect(await st.meshStore.neBrak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "ne_brak" });
    expect(await item()).toMatchObject({ mark: "ok", mark_was_bad: true, status: "open", manual_attempts: 0 });
    expect(await count("mesh_audit_decisions")).toBe(0);
    expect(await count("mesh_audit_cancellations")).toBe(1);
    expect(await itog()).toMatchObject({ status: "proveren", itog: "ne_brak" });   // на экране из трёх статусов «Не брак» = проверен; точный итог — itog
    expect(await st.meshStore.neBrak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "ne_brak", povtor: true });
  });

  it("«Не брак» без брака — 200 без изменений (двойной клик не ошибка), «когда» — время записи, не 1970", async () => {
    await registrar("g2");
    const r = await st.meshStore.neBrak(mid, eid, KTO, gk);
    expect(r).toMatchObject({ ok: true, itog: "ozhidaet", povtor: true });
    expect(r.ok && Date.parse(r.kogda)).toBeGreaterThan(Date.parse("2026-01-01"));
    expect(await st.meshStore.proveren(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "proveren" });
    expect(await st.meshStore.neBrak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "proveren", povtor: true });
    expect((await itog())?.kogda && Date.parse((await itog())!.kogda)).toBeGreaterThan(Date.parse("2026-01-01"));
  });

  it("после отката «Брак» снова записывается без упора в уникальность попытки", async () => {
    expect(await st.meshStore.brak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "brak" });
    expect(await st.meshStore.neBrak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "ne_brak" });
    expect(await st.meshStore.brak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "brak" });
    expect(await item()).toMatchObject({ status: "redo_requested", manual_attempts: 1 });
  });

  it("брак в очереди: «Не брак» оставляет «брак», пока конвейер не подтвердил; ACK cancelled → «не брак», попытка возвращена; ACK too_late — брак остаётся", async () => {
    await d.execute(sql`update mesh_audit_items set status = 'redo_queued' where sku = ${sku}`);
    expect(await st.meshStore.neBrak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "brak" });
    expect(await one(sql`select reason from mesh_audit_marks where sku = ${sku} order by id desc limit 1`)).toEqual({ reason: "release_requested" });
    expect(await items.applyAcks([{ sku, reworkStatus: "too_late" }])).toBe(1);
    expect(await item()).toMatchObject({ status: "redo_queued", rework_status: "too_late" });
    expect(await itog()).toMatchObject({ status: "brak" });
    // повторное «Не брак» после too_late: отказ «жду подтверждения» (pending), а не «снимите в приёмке мешей» (a8 замечание б)
    expect(await st.meshStore.neBrak(mid, eid, KTO, gk)).toMatchObject({ ok: false, http: 409, code: "pending" });
    expect(await items.applyAcks([{ sku, reworkStatus: "cancelled" }])).toBe(1);
    expect(await item()).toMatchObject({ status: "open", manual_attempts: 0, mark: "ok", mark_was_bad: true });
    expect(await itog()).toMatchObject({ status: "proveren", itog: "ne_brak" });
  });

  it("повторный «Брак» в окне ожидания: ACK cancelled снимает ПЕРВОЕ решение и заводит НОВОЕ — отметка «брак» не остаётся без переделки (правка a8 п.2)", async () => {
    await registrar("g5");
    expect(await st.meshStore.brak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "brak" });
    await d.execute(sql`update mesh_audit_items set status = 'redo_queued' where sku = ${sku}`);   // конвейер взял в очередь
    expect(await st.meshStore.neBrak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "brak" });   // release_requested: статус ждёт конвейера
    expect(await st.meshStore.brak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "brak" });     // владелец передумал до ответа: отметка bad снова
    expect(await item()).toMatchObject({ mark: "bad", status: "redo_queued" });
    const старое = await one<{ id: number }>(sql`select id from mesh_audit_decisions where sku = ${sku} and generation_key = ${gk}`);
    expect(await items.applyAcks([{ sku, reworkStatus: "cancelled" }])).toBe(1);   // пришло подтверждение отмены первой переделки
    const теперь = await one<{ id: number; verdict: string }>(sql`select id, verdict from mesh_audit_decisions where sku = ${sku} and generation_key = ${gk}`);
    expect(теперь.id).toBeGreaterThan(старое.id);   // новое решение: DEV заберёт его курсором
    expect(теперь.verdict).toBe("redo");
    expect(await item()).toMatchObject({ mark: "bad", status: "redo_requested", manual_attempts: 1 });
    expect(await countGk("mesh_audit_decisions")).toBe(1);
    expect(await countGk("mesh_audit_cancellations")).toBe(1);
    expect(await itog()).toMatchObject({ itog: "brak" });
  });

  it("обычный ACK cancelled (отметка «ок») новое решение НЕ заводит", async () => {
    await registrar("g6");
    await st.meshStore.brak(mid, eid, KTO, gk);
    await d.execute(sql`update mesh_audit_items set status = 'redo_queued' where sku = ${sku}`);
    await st.meshStore.neBrak(mid, eid, KTO, gk);
    expect(await items.applyAcks([{ sku, reworkStatus: "cancelled" }])).toBe(1);
    expect(await countGk("mesh_audit_decisions")).toBe(0);
    expect(await item()).toMatchObject({ status: "open", mark: "ok" });
  });

  it("две переделки уже были — «Брак» ставит «нужна замена»: итог zamena (отдельная плашка «Ожидает замены»), «Проверен» нельзя, повтор «Брак» — povtor", async () => {
    await registrar("g7");
    await d.execute(sql`update mesh_audit_items set manual_attempts = 2 where sku = ${sku}`);
    expect(await st.meshStore.brak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "zamena" });
    expect(await item()).toMatchObject({ status: "replace_needed", manual_attempts: 2 });
    expect(await itog()).toMatchObject({ status: "brak", itog: "zamena" });
    expect(await st.meshStore.brak(mid, eid, KTO, gk)).toMatchObject({ ok: true, itog: "zamena", povtor: true });
    expect(await st.meshStore.proveren(mid, eid, KTO, gk)).toMatchObject({ ok: false, code: "brak_stoit" });
  });

  it("товара нет в приёмке мешей — 404, ничего не создаётся", async () => {
    for (const f of [st.meshStore.proveren, st.meshStore.brak, st.meshStore.neBrak]) expect(await f(mid, "net-takogo", KTO, "g")).toMatchObject({ ok: false, http: 404, code: "not_found" });
  });

  it("кто — не длиннее 40 знаков (ограничение журнала): длинное обрезается, а не роняет запись", async () => {
    await registrar("g4");
    expect(await st.meshStore.proveren(mid, eid, "x".repeat(80), gk)).toMatchObject({ ok: true });
    expect((await item()).mark_by).toBe("x".repeat(40));
  });

  it("чужой магазин не подмешивается: префикс номера магазина целиком", async () => {
    const other = `${mid}0:${eid}`;
    await items.upsertItems([{ sku: other, generationKey: "g1", role: "стул", modelPath: "y/model.glb" }]);
    await st.meshStore.proveren(mid * 10, eid, KTO, "g1");
    expect((await st.meshStore.chitat(mid))?.has(`${mid * 10}_${eid}`)).toBe(false);
    expect((await st.meshStore.chitat(mid * 10))?.has(`${mid * 10}_${eid}`)).toBe(true);
  });
});
