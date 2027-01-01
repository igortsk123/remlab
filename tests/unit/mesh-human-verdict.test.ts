import { readFileSync, readdirSync } from "node:fs";
import { join } from "node:path";
import { beforeAll, describe, expect, it } from "vitest";
import { sql, type SQL } from "drizzle-orm";
import { checkStateLine, isChecked, ownerStatus, planPress, type Mark, type Press } from "@/lib/mesh-audit/marks";
import { isAccepted } from "@/lib/mesh-audit/rules";

// Z3479 (план Астры №134, О9): «бракует только человек» — машинная подсказка (регистрация меша, «сделана заново», «просмотрено», ответы конвейера) не создаёт
// окончательную ручную отметку (`mesh_audit_items.mark`). Часть М — чистые правила и охрана исходников (идёт в обычном прогоне);
// часть Б — настоящий Postgres, ПУСТАЯ база (TEST_DATABASE_URL, схема db/init), в обычном прогоне пропускается:
//   TEST_DATABASE_URL=postgres://… pnpm vitest run tests/unit/mesh-human-verdict.test.ts
const read = (p: string): string => readFileSync(p, "utf8");
const filesUnder = (dir: string): string[] => readdirSync(dir, { withFileTypes: true }).flatMap((e) => (e.isDirectory() ? filesUnder(join(dir, e.name)) : [join(dir, e.name)]));
/** Исходник без строчных комментариев — слова в пояснениях не считаются кодом. */
const code = (p: string): string => read(p).split("\n").map((l) => l.replace(/\/\/.*$/, "")).join("\n");
/** Кусок исходника от первой строки с `from` до первой строки с `to` (не включая её). */
const between = (src: string, from: string, to: string): string => {
  const a = src.indexOf(from);
  const b = src.indexOf(to, a + 1);
  expect(a, `нет «${from}»`).toBeGreaterThanOrEqual(0);
  expect(b, `нет «${to}»`).toBeGreaterThan(a);
  return src.slice(a, b);
};

const STATUSES = ["open", "redo_requested", "redo_queued", "redo_blocked", "replace_needed"] as const;
const MARKS: (Mark | null)[] = [null, "ok", "bad"];
const MACHINE = [
  { seenAt: null, redoneAt: null, photoStale: false, reworkStatus: null },
  { seenAt: "2026-12-31T10:00:00Z", redoneAt: null, photoStale: false, reworkStatus: null },
  { seenAt: null, redoneAt: "2026-12-31T11:00:00Z", photoStale: true, reworkStatus: "done" },
  { seenAt: "2026-12-31T10:00:00Z", redoneAt: "2026-12-31T11:00:00Z", photoStale: true, reworkStatus: "queued" },
] as const;

describe("ручная отметка: чистые правила (М)", () => {
  it("меш без отметки человека и без решения — «ждёт проверки», что бы ни знала машина (просмотр, «сделана заново», устаревшее фото, ответ конвейера)", () => {
    for (const m of MACHINE) {
      const item = { status: "open", mark: null, markWasBad: false, manualAttempts: 0, ...m };
      expect(ownerStatus(item), JSON.stringify(m)).toBe("ozhidaet");
      expect(isChecked(item), JSON.stringify(m)).toBe(false);
    }
  });
  it("«просмотрено» не равно «проверено»: просмотренный меш принят для прополки болванок, но отметки и итога у него нет", () => {
    const seen = { seenAt: "2026-12-31T10:00:00Z", status: "open", mark: null, markWasBad: false };
    expect(isAccepted(seen)).toBe(true);
    expect(isChecked(seen)).toBe(false);
    expect(ownerStatus(seen)).toBe("ozhidaet");
  });
  it("«сделана заново» — только подсказка владельцу (тон info), итог остаётся «ждёт проверки»", () => {
    const item = { status: "open", manualAttempts: 1, mark: null, redoneAt: "2026-12-31T11:00:00Z", reworkError: null };
    expect(checkStateLine(item)).toEqual({ text: "сделана заново (1 из 2), посмотрите ещё раз", tone: "info" });
    expect(ownerStatus({ status: "open", mark: null, markWasBad: false })).toBe("ozhidaet");
    expect(checkStateLine({ ...item, mark: "ok" })).toBeNull();   // подсказка гаснет, когда человек поставил отметку
  });
  it("«ок» рождается только из нажатия «ок»: ни одно сочетание статуса и отметки не даёт next=ok от «брака»", () => {
    let applied = 0;
    for (const status of STATUSES) for (const mark of MARKS) for (const press of ["ok", "bad"] as Press[]) for (const expected of MARKS) {
      const plan = planPress({ generationKey: "g1", status, manualAttempts: 0, mark }, "g1", press, expected);
      if (!plan.applied) continue;
      applied++;
      if (plan.next === "ok") expect(press, `${status}/${mark}/${press}`).toBe("ok");
      if (plan.decide) expect(press, `${status}/${mark}/${press}`).toBe("bad");   // решение «переделать» — только от «брак»
    }
    expect(applied).toBeGreaterThan(20);   // знаменатель: матрица не пустая (5 статусов × 3 отметки × 2 нажатия, в которых expected совпал с отметкой)
  });
  it("нажатие с чужим ключом модели не применяется — машинная замена модели не оставляет старую отметку", () => {
    for (const mark of MARKS) {
      const plan = planPress({ generationKey: "g2", status: "open", manualAttempts: 0, mark }, "g1", "ok", mark);
      expect(plan).toMatchObject({ applied: false, reason: "stale" });
    }
  });
});

describe("ручная отметка: пишет только человек (охрана исходников, М)", () => {
  const ITEMS = /\bmark(At|By|WasBad)?\s*:/;
  it("значение в колонки mark / markAt / markBy / markWasBad карточки кладёт один файл — repo-marks.ts, и только в ответ на нажатие", () => {
    const writers = [...filesUnder("lib"), ...filesUnder("app")]
      .filter((f) => /\.tsx?$/.test(f))
      .filter((f) => code(f).includes("meshAuditItems"))
      .filter((f) => /\.set\(\{[^}]*\bmark(At|By|WasBad)?\s*:/s.test(code(f)))
      .sort();
    expect(writers).toEqual(["lib/mesh-audit/repo-marks.ts"]);
    const rm = code("lib/mesh-audit/repo-marks.ts");
    expect(rm).toContain(".set({ mark: plan.next, markAt: now, markBy: plan.next ? p.reviewer : null, markWasBad: plan.wasBad, updatedAt: now })");
    expect(rm.match(/\.update\(meshAuditItems\)/g)?.length).toBe(1);
  });
  it("pressMark зовут только страница-нажатие /api/lab/mesh-audit/marks и адаптер Каталога — больше никто (в конвейерных путях его нет)", () => {
    const callers = [...filesUnder("lib"), ...filesUnder("app")]
      .filter((f) => /\.tsx?$/.test(f) && f !== "lib/mesh-audit/repo-marks.ts")
      .filter((f) => /\bpressMark\(/.test(code(f)) && code(f).includes("repo-marks"))
      .filter((f) => !f.startsWith("lib/cutout-check") && !f.startsWith("app/api/lab/cutout-check"))
      .sort();
    expect(callers).toEqual(["app/api/lab/mesh-audit/marks/route.ts", "lib/admin/magaziny/proverka-store-mesh.ts"]);
  });
  it("регистрация меша (upsertItems) отметку только сбрасывает: каждая из четырёх колонок — «та же, если модель та же, иначе пусто»", () => {
    const up = between(code("lib/mesh-audit/repo-items.ts"), "onConflictDoUpdate", "return items.length");
    const lines = up.split("\n").filter((l) => ITEMS.test(l));
    expect(lines.length).toBe(4);
    for (const l of lines) expect(l, l.trim()).toMatch(/case when \$\{same\} then \$\{meshAuditItems\.mark\w*\} else (null|false) end/);
  });
  it("«просмотрено» меняет только seenAt, ответы конвейера (ACK) — только статус и состояние переделки, отметку не трогают", () => {
    const src = code("lib/mesh-audit/repo-items.ts");
    const seen = between(src, "export async function markSeen", "export async function acceptedGenerationKeys");
    expect(seen).toContain(".set({ seenAt: new Date() })");
    const acks = between(src, "async function ackCancelled", "export async function retireItems");
    const sets = acks.split("\n").filter((l) => l.includes(".set("));
    expect(sets.length).toBe(2);   // ackCancelled и applyAcks — по одной строке .set(…)
    for (const s of sets) expect(s, s).not.toMatch(ITEMS);
  });
});

const url = process.env.TEST_DATABASE_URL;

describe.skipIf(!url)("ручная отметка: машина её не ставит (Postgres, пустая база) (Б)", () => {
  let items: typeof import("@/lib/mesh-audit/repo-items");
  let m: typeof import("@/lib/mesh-audit/repo-marks");
  let d: ReturnType<typeof import("@/lib/db").db>;
  const sku = `z3479:${Date.now()}`;
  let id = 0;
  const one = async <T,>(q: SQL): Promise<T> => ((await d.execute(q)) as unknown as T[])[0]!;
  const row = () => one<{ mark: string | null; mark_by: string | null; mark_at: Date | null; mark_was_bad: boolean; status: string; redone_at: Date | null; seen_at: Date | null }>(
    sql`select mark, mark_by, mark_at, mark_was_bad, status, redone_at, seen_at from mesh_audit_items where sku = ${sku}`);
  const journal = async () => (await one<{ c: number }>(sql`select count(*)::int as c from mesh_audit_marks where sku = ${sku}`)).c;
  const reg = (gk: string) => items.upsertItems([{ sku, generationKey: gk, role: "диван", modelPath: "x/model.glb" }]);

  beforeAll(async () => {
    process.env.DATABASE_URL = url;
    d = (await import("@/lib/db")).db();
    items = await import("@/lib/mesh-audit/repo-items");
    m = await import("@/lib/mesh-audit/repo-marks");
    await reg("g1");
    id = (await one<{ id: number }>(sql`select id from mesh_audit_items where sku = ${sku}`)).id;
  });

  it("регистрация меша конвейером, повторная регистрация и «просмотрено»: отметки нет, журнала нажатий нет, итог «ждёт проверки»", async () => {
    await reg("g1");
    expect(await items.markSeen([id])).toBe(1);
    const r = await row();
    expect(r).toMatchObject({ mark: null, mark_by: null, mark_at: null, mark_was_bad: false, status: "open" });
    expect(r.seen_at).not.toBeNull();
    expect(ownerStatus({ status: r.status, mark: r.mark, markWasBad: r.mark_was_bad })).toBe("ozhidaet");
    expect(await journal()).toBe(0);
  });

  it("ответы конвейера (ACK) без нажатия человека отметку не создают: ни «в работе», ни «отменено»", async () => {
    await items.applyAcks([{ sku, reworkStatus: "queued" }, { sku, reworkStatus: "cancelled" }, { sku, reworkStatus: "done" }]);
    expect(await row()).toMatchObject({ mark: null, mark_by: null, mark_at: null, status: "open" });
    expect(await journal()).toBe(0);
  });

  it("человек нажал «брак» — отметка есть, автор записан; новая модель от машины сбрасывает отметку и автора, «сделана заново» — подсказка, не отметка", async () => {
    const r1 = await m.pressMark({ itemId: id, generationKey: "g1", press: "bad", expected: null, reviewer: "Аня", idemKey: `z3479-bad-${Date.now()}` });
    expect(r1.http).toBe(200);
    expect(await row()).toMatchObject({ mark: "bad", mark_by: "Аня" });
    await reg("g2");   // конвейер перегнал меш: новое поколение
    const r2 = await row();
    expect(r2).toMatchObject({ mark: null, mark_by: null, mark_at: null, mark_was_bad: false, status: "open" });
    expect(r2.redone_at).not.toBeNull();
    expect(ownerStatus({ status: r2.status, mark: r2.mark, markWasBad: r2.mark_was_bad })).toBe("ozhidaet");
    expect(await journal()).toBe(1);   // журнал человека остался, новых строк машина не добавила
  });

  it("«проверен» ставит только нажатие «ок» на текущую модель: нажатие со старым ключом отклонено и отметку не меняет", async () => {
    const old = await m.pressMark({ itemId: id, generationKey: "g1", press: "ok", expected: null, reviewer: "Аня", idemKey: `z3479-old-${Date.now()}` });
    expect(old.http).toBe(409);
    expect((await row()).mark).toBeNull();
    const now = await m.pressMark({ itemId: id, generationKey: "g2", press: "ok", expected: null, reviewer: "Аня", idemKey: `z3479-ok-${Date.now()}` });
    expect(now.http).toBe(200);
    expect(await row()).toMatchObject({ mark: "ok", mark_by: "Аня" });
  });
});
