import { sql } from "drizzle-orm";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { FURNITURE_MARK } from "@/contracts/partner-api";
import { moneyDbUrl, openMoneyDb, type MoneyDb } from "./lk-money-fixture";

// Z2977 (план Астры №064): резерв и завершение. «Одно принятое платное задание уменьшает доступное количество ровно один раз.»
// Правило после слова владельца TG 2000 (01.01, решение Астры №3): платим за ЗАКОНЧЕННУЮ планировку. До окончания — только резерв (1 единица придержана),
// при окончании резерв становится расходом (charge) ровно один раз; ошибка, отмена, истечение и «не план» до окончания — возврат (refund).
// Повтор расчёта, одновременные расчёты, тур, мебель и повторные сборки расход не добавляют. Мебель и 3D в расчёте не участвуют — ими занимаются №067 и №084.
// Тест идёт на НАСТОЯЩЕМ коде приёма и расчёта (`lib/partner-api/limit.ts`, `settle.ts`) и пустой локальной базе; данные — заготовка №061 (lk-money-fixture.ts).
// Гоняется только при TEST_DATABASE_URL (пустая), иначе пропускается.
//
// ПОКА settle.ts НЕ ПОПРАВЛЕН (Z4054): в main расчёт (`CHARGED`, Z152-n1) списывает done ТОЛЬКО с отметкой «мебель есть» (`error_code = furniture`), а done без неё возвращает —
// это против слова владельца TG 2000 (платим за законченный план, мебель и 3D в счёте не участвуют). Чтобы тест шёл зелёным на main, «закончено» здесь = done + отметка `DONE_MARK`;
// само правило TG 2000 — в последнем тесте, помеченном `it.fails` (done БЕЗ отметки обязан дать расход). Когда Z4054 влит, тест станет красным: тогда убрать `.fails` и `DONE_MARK`
// (done без отметки = расход, а «done + метка» — тот же расход).
const DONE_MARK = FURNITURE_MARK;

const URL = moneyDbUrl();

type Lib = {
  limit: typeof import("@/lib/partner-api/limit");
  settle: typeof import("@/lib/partner-api/settle");
  dbMod: typeof import("@/lib/db");
};

describe.skipIf(!URL)("резерв и завершение: платное задание уменьшает пакет ровно один раз (real postgres)", () => {
  let m: MoneyDb;
  let L: Lib;
  let n = 0;

  beforeAll(async () => {
    process.env.DATABASE_URL = URL;
    process.env.PARTNER_API = "1";
    m = await openMoneyDb(URL);
    L = { limit: await import("@/lib/partner-api/limit"), settle: await import("@/lib/partner-api/settle"), dbMod: await import("@/lib/db") };
  }, 660_000);
  afterAll(async () => {
    if (m) await m.close();
  });
  beforeEach(async () => {
    await m.wipe();
  });

  /** Компания с платным пакетом на `size` планировок. */
  const company = async (size: number, o: { stopped?: boolean } = {}): Promise<string> => {
    const id = await m.company(`c${++n}`, { mode: "live", stopped: o.stopped });
    if (size > 0) await m.pack(id, { qty: size, kind: "paid" });
    return id;
  };
  /** Принять задание как это делает приём: строка задания и резерв настоящим кодом. */
  const accept = async (partnerId: string, suffix: string, status: "queued" | "running" | "done" | "failed" | "cancelled" | "expired" = "queued") => {
    const jobId = await m.job(partnerId, suffix, { status });
    const r = await L.dbMod.db().transaction((tx) => L.limit.reserve(tx, partnerId, jobId));
    return { jobId, r };
  };
  const setStatus = async (jobId: string, status: string, patch: { errorCode?: string | null; readSource?: string | null; noMark?: boolean } = {}): Promise<void> => {
    const code = patch.errorCode !== undefined ? patch.errorCode : status === "done" && !patch.noMark ? DONE_MARK : null;   // done по умолчанию — с отметкой (см. шапку)
    await m.sql`update trial_jobs set status = ${status}, error_code = ${code}, read_source = ${patch.readSource ?? null} where id = ${jobId}`;
  };
  const settle = (jobId: string) => L.settle.settleIfOn(L.dbMod.db(), sql`${jobId}`);
  const rowsOf = async (jobId: string) =>
    (await m.sql`select kind, qty from partner_limit_ledger where job_id = ${jobId} order by id`) as unknown as { kind: string; qty: number }[];
  const view = (partnerId: string) => L.limit.limitView(partnerId);

  it("приём: одна строка резерва −1, остаток уменьшился на 1, единица придержана", async () => {
    const c = await company(10);
    const { jobId, r } = await accept(c, "a1");
    expect(r).toEqual({ ok: true, remaining: 9, low: false });
    expect(await rowsOf(jobId)).toEqual([{ kind: "reserve", qty: -1 }]);
    expect(await m.balance(c)).toBe(9);
    expect(await view(c)).toMatchObject({ remaining: 9, total: 10, reserved: 1 });
  });

  // Z2977 круг 5 (возврат c2, поломка r25 «07»): основной платный путь кабинета — загрузка СОТРУДНИКОМ: приём с автором (`staffId`) идёт отдельной веткой `reserve`
  // (строка журнала со `staff_id`). С ключом API автора нет — `staffId = null`, та же ветка, колонка пустая. Каждая ветка — ровно одна строка резерва −1.
  it.each([
    ["сотрудник компании (загрузка в кабинете)", "staff"],
    ["ключ API (автора нет, null)", "null"],
  ] as const)("приём с автором — %s: одна строка резерва −1 с этим автором, остаток 9, придержана одна", async (_imya, kto) => {
    const c = await company(10);
    const staffId = kto === "staff" ? await m.staff(c) : null;
    const jobId = await m.job(c, `s-${kto}`, { status: "queued", staffId });
    const r = await L.dbMod.db().transaction((tx) => L.limit.reserve(tx, c, jobId, staffId));
    expect(r).toEqual({ ok: true, remaining: 9, low: false });
    const rows = (await m.sql`select kind, qty, staff_id::int as staff_id from partner_limit_ledger where job_id = ${jobId} order by id`) as unknown as { kind: string; qty: number; staff_id: number | null }[];
    expect(rows).toEqual([{ kind: "reserve", qty: -1, staff_id: staffId === null ? null : Number(staffId) }]);   // номер сотрудника приходит из базы строкой (bigint) — сверяем числом
    if (staffId !== null) expect(Number(staffId)).toBeGreaterThan(0);
    expect(await m.balance(c)).toBe(9);
    expect(await view(c)).toMatchObject({ remaining: 9, total: 10, reserved: 1 });
  });

  it("пока планировка не закончена (в очереди, в работе) расчёта нет: резерв держится, расхода и возврата нет", async () => {
    const c = await company(10);
    const a = await accept(c, "q1", "queued");
    const b = await accept(c, "r1", "running");
    expect(await settle(a.jobId)).toBe(true);
    expect(await settle(b.jobId)).toBe(true);
    expect(await rowsOf(a.jobId)).toEqual([{ kind: "reserve", qty: -1 }]);
    expect(await rowsOf(b.jobId)).toEqual([{ kind: "reserve", qty: -1 }]);
    expect(await m.balance(c)).toBe(8);
    expect(await view(c)).toMatchObject({ remaining: 8, reserved: 2 });
  });

  it("планировка закончена: резерв становится расходом charge (qty 0) — остаток не меняется второй раз, резерв закрыт", async () => {
    const c = await company(10);
    const { jobId } = await accept(c, "d1");
    await setStatus(jobId, "done");
    expect(await settle(jobId)).toBe(true);
    expect(await rowsOf(jobId)).toEqual([{ kind: "reserve", qty: -1 }, { kind: "charge", qty: 0 }]);
    expect(await m.balance(c)).toBe(9);
    expect(await view(c)).toMatchObject({ remaining: 9, total: 10, reserved: 0 });
  });

  it("расчёт повторили (подряд и одновременно пятью вызовами) — расход один, остаток 9", async () => {
    const c = await company(10);
    const { jobId } = await accept(c, "d2");
    await setStatus(jobId, "done");
    expect(await settle(jobId)).toBe(true);
    expect(await settle(jobId)).toBe(true);   // повтор молча отбрасывается, а не падает
    expect(await Promise.all([1, 2, 3, 4, 5].map(() => settle(jobId)))).toEqual([true, true, true, true, true]);
    const settled = (await rowsOf(jobId)).filter((x) => x.kind === "charge" || x.kind === "refund");
    expect(settled).toEqual([{ kind: "charge", qty: 0 }]);
    expect(await m.balance(c)).toBe(9);
  });

  it("после окончания дальнейшая жизнь задания расхода не добавляет: повторный итог, правка результата, повторная сборка", async () => {
    const c = await company(10);
    const { jobId } = await accept(c, "d3");
    await setStatus(jobId, "done");
    await settle(jobId);
    await m.sql`update trial_jobs set result = ${m.sql.json({ rebuilt: 1 })}, finished_at = now() where id = ${jobId}`;
    await settle(jobId);
    await setStatus(jobId, "done");
    await settle(jobId);
    expect(await m.balance(c)).toBe(9);
    expect((await rowsOf(jobId)).map((x) => x.kind)).toEqual(["reserve", "charge"]);
  });

  it("ошибка, отмена, истечение до окончания — резерв возвращается одной строкой refund +1, остаток прежний, резерв закрыт", async () => {
    for (const status of ["failed", "cancelled", "expired"] as const) {
      const c = await company(10);
      const { jobId } = await accept(c, `e-${status}`);
      await setStatus(jobId, status);
      await settle(jobId);
      await settle(jobId);
      expect(await rowsOf(jobId), status).toEqual([{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }]);
      expect(await m.balance(c), status).toBe(10);
      expect(await view(c), status).toMatchObject({ remaining: 10, reserved: 0 });
    }
  });

  it("«не план» (статус failed с кодом not_plan) и done с результатом из кэша вместо чтения — не расход: возврат", async () => {
    const c = await company(10);
    const a = await accept(c, "np");
    await setStatus(a.jobId, "failed", { errorCode: "not_plan" });
    await settle(a.jobId);
    const b = await accept(c, "rc");
    await setStatus(b.jobId, "done", { readSource: "cache" });
    await settle(b.jobId);
    expect((await rowsOf(a.jobId)).map((x) => x.kind)).toEqual(["reserve", "refund"]);
    expect((await rowsOf(b.jobId)).map((x) => x.kind)).toEqual(["reserve", "refund"]);
    expect(await m.balance(c)).toBe(10);
  });

  it("расчёт без резерва ничего не пишет (задание не принимали)", async () => {
    const c = await company(10);
    const jobId = await m.job(c, "norez", { status: "done" });
    expect(await settle(jobId)).toBe(true);
    expect(await rowsOf(jobId)).toEqual([]);
    expect(await m.balance(c)).toBe(10);
  });

  it("десять принятых заданий подряд: остаток 10 → 0, одиннадцатое отказ limit_exhausted без новых строк; после окончания остаток тот же", async () => {
    const c = await company(10);
    const ids: string[] = [];
    for (let i = 1; i <= 10; i++) {
      const { jobId, r } = await accept(c, `t${i}`);
      expect(r).toEqual({ ok: true, remaining: 10 - i, low: expect.any(Boolean) });
      ids.push(jobId);
    }
    const before = await m.balance(c);
    const extra = await m.job(c, "t11");
    const r = await L.dbMod.db().transaction((tx) => L.limit.reserve(tx, c, extra));
    expect(r).toEqual({ ok: false, error: "limit_exhausted" });
    expect(await rowsOf(extra)).toEqual([]);
    expect(before).toBe(0);
    for (const id of ids) {
      await setStatus(id, "done");
      await settle(id);
    }
    expect(await m.balance(c)).toBe(0);
    expect(await view(c)).toMatchObject({ remaining: 0, reserved: 0 });
  });

  it("последняя единица при двух одновременных приёмах достаётся одному; второй получает limit_exhausted, в журнале один резерв", async () => {
    const c = await company(1);
    const j1 = await m.job(c, "g1");
    const j2 = await m.job(c, "g2");
    const res = await Promise.all([j1, j2].map((j) => L.dbMod.db().transaction((tx) => L.limit.reserve(tx, c, j))));
    expect(res.filter((x) => x.ok)).toHaveLength(1);
    expect(res.filter((x) => !x.ok).map((x) => (x as { error: string }).error)).toEqual(["limit_exhausted"]);
    expect(await m.balance(c)).toBe(0);
    const reserves = await m.sql`select count(*)::int as n from partner_limit_ledger where partner_id = ${c} and kind = 'reserve'`;
    expect(reserves[0]!.n).toBe(1);
  });

  it("остановленная компания: приём отказ stopped, в журнале только её пакет", async () => {
    const c = await company(5, { stopped: true });
    const jobId = await m.job(c, "st");
    const r = await L.dbMod.db().transaction((tx) => L.limit.reserve(tx, c, jobId));
    expect(r).toEqual({ ok: false, error: "stopped" });
    expect(await rowsOf(jobId)).toEqual([]);
    expect(await m.balance(c)).toBe(5);
  });

  it("чужой пакет не затронут: у соседней компании остаток и резервы прежние", async () => {
    const a = await company(10);
    const b = await company(7);
    const { jobId } = await accept(a, "x1");
    await setStatus(jobId, "done");
    await settle(jobId);
    expect(await m.balance(a)).toBe(9);
    expect(await m.balance(b)).toBe(7);
    expect(await view(b)).toMatchObject({ remaining: 7, reserved: 0 });
  });

  // ❗ Правило TG 2000 против кода main (найдено при возврате Z2977): планировка закончена (done), мебели нет — платим всё равно. Сейчас `settle.ts` отдаёт refund,
  // поэтому тест помечен `fails`; когда Z4054 поправит `CHARGED`, он станет красным — убрать `.fails` и `DONE_MARK` (см. шапку).
  it.fails("TG 2000: done БЕЗ отметки мебели — тоже расход, а не возврат (мебель в счёте не участвует)", async () => {
    const c = await company(10);
    const { jobId } = await accept(c, "nf");
    await setStatus(jobId, "done", { noMark: true });
    await settle(jobId);
    expect((await rowsOf(jobId)).map((x) => x.kind)).toEqual(["reserve", "charge"]);
    expect(await m.balance(c)).toBe(9);
  });
});
