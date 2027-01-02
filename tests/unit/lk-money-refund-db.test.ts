import { promises as fs } from "node:fs";
import path from "node:path";
import { sql } from "drizzle-orm";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import { FURNITURE_MARK } from "@/contracts/partner-api";
import { moneyDbUrl, openMoneyDb, type MoneyDb } from "./lk-money-fixture";

// Z4154 (план Астры №065): возврат резерва при ошибке, отмене и истечении ДО готовности планировки. Правило владельца TG 2000 (01.01): платим за ЗАКОНЧЕННУЮ
// планировку; не дошла до готовности (сбой, «не план», отмена, срок, брошенное ожидание) — резерв возвращается одной строкой refund +1, остаток прежний.
// Одно задание → один резерв → один итог: после возврата позднее «готово» ничего не списывает, после списания позднее срок ничего не возвращает.
//
// Идёт через НАСТОЯЩИЕ пути кода, которые закрывают задание партнёра, не через ручную запись журнала:
//   • сбой воркера `failJob` (lib/trial/repo-worker.ts): не повторяемый — возврат; повторяемый с попытками — в очередь, резерв держится, возврат только с последней попыткой;
//   • исчерпанные попытки с истёкшей арендой `exhaustExpired` (lease_lost); сутки на очереди «за сутки» `failOverdueQueue` (stale);
//   • уборка `trialRetention` (lib/trial/retention.ts): зависшее старше суток (stale) и брошенное ожидание «Далее» старше 72 ч (abandoned);
//   • отмена и истечение: кода, который ставит cancelled/expired задание партнёра до готовности, в main нет (cancelled пишет только админская правка), поэтому статус ставит
//     тест, а расчёт — настоящий таймерный `settleAll` (страховка, что резерв не остаётся навсегда).
// Проверяется и то, чего НЕ должно быть: повтор, параллельные вызовы, живая аренда, ожидание «Далее», повторяемый сбой, задание без партнёра (обычный /try),
// соседняя компания — возврата нет; списание после «готово» (с отметкой) не превращается в возврат при последующем истечении срока.
// ЧЕГО ЗДЕСЬ НЕТ: самого списания и приёма (№064, lk-money-charge-db), наличия мебели (№067), продления тура (№069), вида «Истории» (lib/lk/ledger).
// Гоняется только при TEST_DATABASE_URL (пустая локальная), иначе пропускается. Заготовка — lk-money-fixture.ts (№061).
//
// «Готово» здесь = done + отметка мебели (`FURNITURE_MARK`): так расчёт в этой ветке (Z2977) определяет законченную планировку. Когда Z4054 уберёт это условие из `settle.ts`,
// done без отметки тоже станет расходом — тесты возврата (failed/cancelled/expired/не чтение) от этого не меняются.
const DONE_MARK = FURNITURE_MARK;

const URL = moneyDbUrl();
const DIR = path.join(process.cwd(), ".vitest", `lk-money-refund-${process.pid}`);

type Lib = {
  limit: typeof import("@/lib/partner-api/limit");
  settle: typeof import("@/lib/partner-api/settle");
  worker: typeof import("@/lib/trial/repo-worker");
  retention: typeof import("@/lib/trial/retention");
  dbMod: typeof import("@/lib/db");
};
type Row = { kind: string; qty: number };

describe.skipIf(!URL)("возврат резерва до готовности планировки: ошибка, отмена, истечение (real postgres)", () => {
  let m: MoneyDb;
  let L: Lib;
  let n = 0;
  const saved: Record<string, string | undefined> = {};

  beforeAll(async () => {
    for (const k of ["DATABASE_URL", "PARTNER_API", "TRIAL_DIR"]) saved[k] = process.env[k];
    process.env.DATABASE_URL = URL;
    process.env.PARTNER_API = "1";
    process.env.TRIAL_DIR = DIR;
    await fs.mkdir(DIR, { recursive: true });
    m = await openMoneyDb(URL);
    L = {
      limit: await import("@/lib/partner-api/limit"),
      settle: await import("@/lib/partner-api/settle"),
      worker: await import("@/lib/trial/repo-worker"),
      retention: await import("@/lib/trial/retention"),
      dbMod: await import("@/lib/db"),
    };
  }, 660_000);
  afterAll(async () => {
    if (m) {
      await m.sql`delete from trial_jobs where id like 'lkm-job-%' and partner_id is null`;
      await m.close();
    }
    for (const [k, v] of Object.entries(saved)) {
      if (v === undefined) delete process.env[k];
      else process.env[k] = v;
    }
    await fs.rm(DIR, { recursive: true, force: true }).catch(() => undefined);
  });
  beforeEach(async () => {
    await m.sql`delete from trial_jobs where id like 'lkm-job-%' and partner_id is null`;
    await m.wipe();
  });

  const company = async (size: number): Promise<string> => {
    const id = await m.company(`r${++n}`, { mode: "live" });
    if (size > 0) await m.pack(id, { qty: size, kind: "paid" });
    return id;
  };
  /** Принять задание настоящим кодом: строка задания, резерв −1. `o.at` — когда принято (возраст задания). */
  const accept = async (partnerId: string, suffix: string, o: { at?: Date | string; speed?: "online" | "queue" } = {}) => {
    const jobId = await m.job(partnerId, suffix, { status: "queued", at: o.at });
    if (o.speed) await m.sql`update trial_jobs set partner_speed = ${o.speed} where id = ${jobId}`;
    const r = await L.dbMod.db().transaction((tx) => L.limit.reserve(tx, partnerId, jobId));
    expect(r.ok).toBe(true);
    return jobId;
  };
  /** Воркер взял задание: running, попытка `attempt` из `max`, аренда живая (`leaseSec` > 0) или истёкшая (< 0). */
  const lease = async (jobId: string, o: { attempt?: number; max?: number; leaseSec?: number } = {}) => {
    const token = `tok-${jobId}`.padEnd(20, "x").slice(0, 40);
    await m.sql`update trial_jobs set status = 'running', attempt = ${o.attempt ?? 1}, max_attempts = ${o.max ?? 2}, lease_token = ${token},
      lease_until = now() + make_interval(secs => ${o.leaseSec ?? 600}::int) where id = ${jobId}`;
    return { id: jobId, attempt: o.attempt ?? 1, leaseToken: token };
  };
  const rowsOf = async (jobId: string) => (await m.sql`select kind, qty from partner_limit_ledger where job_id = ${jobId} order by id`) as unknown as Row[];
  const RESERVED: Row[] = [{ kind: "reserve", qty: -1 }];
  const REFUNDED: Row[] = [{ kind: "reserve", qty: -1 }, { kind: "refund", qty: 1 }];
  const CHARGED: Row[] = [{ kind: "reserve", qty: -1 }, { kind: "charge", qty: 0 }];
  const view = (partnerId: string) => L.limit.limitView(partnerId);
  const events = async (jobId: string) =>
    (await m.sql`select type, payload->>'reason' as reason from partner_webhook_outbox where job_id = ${jobId} and type like 'plan.%' order by id`) as unknown as { type: string; reason: string | null }[];
  const status = async (jobId: string) => String((await m.sql`select status from trial_jobs where id = ${jobId}`)[0]!.status);
  const retention = () => L.dbMod.db().transaction((tx) => L.retention.trialRetention(tx, new Date(), process.env));
  /** Вернулось ровно одно: резерв закрыт возвратом, остаток целый, придержанного нет. */
  const expectRefunded = async (partnerId: string, jobId: string, size = 10) => {
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
    expect(await m.balance(partnerId)).toBe(size);
    expect(await view(partnerId)).toMatchObject({ remaining: size, total: size, reserved: 0 });
  };

  // ── ошибка воркера ────────────────────────────────────────────────────────────────────────────
  it.each([
    ["наш сбой (internal)", "internal", "error"],
    ["модель не смогла (vlm_error)", "vlm_error", "error"],
    ["не уложились во время (timeout)", "timeout", "error"],
    ["«не план» (not_plan)", "not_plan", "not_plan"],
    ["файл не читается (pdf_unreadable)", "pdf_unreadable", "error"],
  ] as const)("ошибка воркера без повтора — %s: резерв возвращается одной строкой, партнёру уходит plan.failed один раз", async (_imya, code, reason) => {
    const c = await company(10);
    const jobId = await accept(c, `w-${code}`);
    const f = await lease(jobId);
    expect(await L.worker.failJob({ ...f, code, retryable: false })).toBe("failed");
    await expectRefunded(c, jobId);
    expect(await events(jobId)).toEqual([{ type: "plan.failed", reason }]);
  });

  it("повторяемый сбой, попытки есть: задание снова в очереди, резерв придержан, возврата ещё нет; последняя попытка — возврат один", async () => {
    const c = await company(10);
    const jobId = await accept(c, "retry");
    const first = await lease(jobId, { attempt: 1, max: 2 });
    expect(await L.worker.failJob({ ...first, code: "internal", retryable: true })).toBe("queued");
    expect(await status(jobId)).toBe("queued");
    expect(await rowsOf(jobId)).toEqual(RESERVED);
    expect(await m.balance(c)).toBe(9);
    expect(await view(c)).toMatchObject({ remaining: 9, reserved: 1 });
    expect(await events(jobId)).toEqual([]);
    const second = await lease(jobId, { attempt: 2, max: 2 });
    expect(await L.worker.failJob({ ...second, code: "internal", retryable: true })).toBe("failed");
    await expectRefunded(c, jobId);
  });

  it("«ждёт мощности» (waiting_capacity): попытка не тратится, резерв придержан; за потолком ожидания — отказ stale и возврат", async () => {
    const c = await company(10);
    const jobId = await accept(c, "cap");
    const f = await lease(jobId);
    expect(await L.worker.failJob({ ...f, code: "waiting_capacity", retryable: true })).toBe("queued");
    expect(await rowsOf(jobId)).toEqual(RESERVED);
    await m.sql`update trial_jobs set waiting_since = now() - interval '100 hours' where id = ${jobId}`;   // дальше любого потолка ожидания
    const g = await lease(jobId, { attempt: 1 });
    const r = await L.worker.failJob({ ...g, code: "waiting_capacity", retryable: true });
    expect(r).toMatchObject({ waitCap: expect.any(Number) });
    expect(await status(jobId)).toBe("failed");
    expect(String((await m.sql`select error_code from trial_jobs where id = ${jobId}`)[0]!.error_code)).toBe("stale");
    await expectRefunded(c, jobId);
  });

  it("сбой повторили (подряд и пятью вызовами сразу): возврат один, остаток 10, сообщение одно", async () => {
    const c = await company(10);
    const jobId = await accept(c, "again");
    const f = await lease(jobId);
    const res = await Promise.all([1, 2, 3, 4, 5].map(() => L.worker.failJob({ ...f, code: "internal", retryable: false })));
    expect(res.filter((x) => x === "failed")).toHaveLength(1);
    expect(res.filter((x) => x === "lease_lost")).toHaveLength(4);
    expect(await L.worker.failJob({ ...f, code: "internal", retryable: false })).toBe("lease_lost");
    await expectRefunded(c, jobId);
    expect((await events(jobId)).map((x) => x.type)).toEqual(["plan.failed"]);
  });

  it("сбой с чужой арендой (другой токен или попытка) ничего не возвращает: задание идёт, резерв держится", async () => {
    const c = await company(10);
    const jobId = await accept(c, "foreign");
    const f = await lease(jobId, { attempt: 1 });
    expect(await L.worker.failJob({ ...f, leaseToken: "чужой-токен-аренды-0000", code: "internal", retryable: false })).toBe("lease_lost");
    expect(await L.worker.failJob({ ...f, attempt: 2, code: "internal", retryable: false })).toBe("lease_lost");
    expect(await status(jobId)).toBe("running");
    expect(await rowsOf(jobId)).toEqual(RESERVED);
    expect(await m.balance(c)).toBe(9);
  });

  // ── истечение: аренда, очередь «за сутки», уборка ───────────────────────────────────────────────
  it("попытки кончились, аренда истекла (exhaustExpired): lease_lost и возврат; есть попытки или аренда живая — не трогает", async () => {
    const c = await company(10);
    const dead = await accept(c, "x-dead");
    const spare = await accept(c, "x-spare");
    const live = await accept(c, "x-live");
    await lease(dead, { attempt: 2, max: 2, leaseSec: -60 });
    await lease(spare, { attempt: 1, max: 2, leaseSec: -60 });
    await lease(live, { attempt: 2, max: 2, leaseSec: 600 });
    expect(await L.worker.exhaustExpired()).toBeGreaterThanOrEqual(1);   // функция работает по всей базе: считаем только свои строки ниже
    await L.worker.exhaustExpired();   // повтор — своё задание второй раз не закрывается (ниже журнал прежний)
    expect(await rowsOf(dead)).toEqual(REFUNDED);
    expect(String((await m.sql`select error_code from trial_jobs where id = ${dead}`)[0]!.error_code)).toBe("lease_lost");
    expect(await rowsOf(spare)).toEqual(RESERVED);
    expect(await rowsOf(live)).toEqual(RESERVED);
    expect(await m.balance(c)).toBe(8);   // 10 − 3 резерва + 1 возврат
    expect(await view(c)).toMatchObject({ remaining: 8, reserved: 2 });
  });

  it("очередь «за сутки» (queue): старше 24 ч в очереди — stale и возврат; свежее, режим online и задание без партнёра — не трогает", async () => {
    const c = await company(10);
    const old = await accept(c, "q-old", { speed: "queue", at: new Date(Date.now() - 25 * 3_600_000) });
    const fresh = await accept(c, "q-new", { speed: "queue", at: new Date(Date.now() - 2 * 3_600_000) });
    const online = await accept(c, "q-onl", { speed: "online", at: new Date(Date.now() - 48 * 3_600_000) });
    await m.sql`insert into trial_jobs (id, status, input_mime, input_bytes, partner_speed, created_at)
      values ('lkm-job-np-q', 'queued', 'image/png', 1, 'queue', now() - interval '30 hours')`;   // обычный /try: партнёра нет
    expect(await L.worker.failOverdueQueue()).toBeGreaterThanOrEqual(1);
    await L.worker.failOverdueQueue();
    expect(await rowsOf(old)).toEqual(REFUNDED);
    expect(await status(old)).toBe("failed");
    expect(await rowsOf(fresh)).toEqual(RESERVED);
    expect(await rowsOf(online)).toEqual(RESERVED);
    expect(await status("lkm-job-np-q")).toBe("queued");
    expect(await m.balance(c)).toBe(8);
  });

  it("уборка: зависшее старше суток (stale) возвращается; идущее с живой арендой и свежее — нет", async () => {
    const c = await company(10);
    const hung = await accept(c, "s-hung", { at: new Date(Date.now() - 30 * 3_600_000) });
    const busy = await accept(c, "s-busy", { at: new Date(Date.now() - 30 * 3_600_000) });
    const fresh = await accept(c, "s-new", { at: new Date(Date.now() - 1 * 3_600_000) });
    await lease(busy, { leaseSec: 600 });
    await retention();
    await retention();
    expect(await rowsOf(hung)).toEqual(REFUNDED);
    expect(String((await m.sql`select error_code from trial_jobs where id = ${hung}`)[0]!.error_code)).toBe("stale");
    expect(await rowsOf(busy)).toEqual(RESERVED);
    expect(await rowsOf(fresh)).toEqual(RESERVED);
    expect(await m.balance(c)).toBe(8);
  });

  it("брошенное ожидание «Далее»: до 72 ч резерв держится (человек думает), после — abandoned и возврат", async () => {
    const c = await company(10);
    const waiting = await accept(c, "a-wait", { at: new Date(Date.now() - 40 * 3_600_000) });
    const abandoned = await accept(c, "a-gone", { at: new Date(Date.now() - 80 * 3_600_000) });
    await m.sql`update trial_jobs set komnaty_state = 'wait' where id in (${waiting}, ${abandoned})`;
    await retention();
    expect(await rowsOf(waiting)).toEqual(RESERVED);
    expect(await status(waiting)).toBe("queued");
    expect(await rowsOf(abandoned)).toEqual(REFUNDED);
    expect(String((await m.sql`select error_code from trial_jobs where id = ${abandoned}`)[0]!.error_code)).toBe("abandoned");
    expect(await m.balance(c)).toBe(9);
  });

  // ── отмена и истечение статусом (расчёт — таймерный settleAll) ─────────────────────────────────────
  it.each([["отменено", "cancelled", "cancelled"], ["срок вышел до готовности", "expired", "expired"], ["сбой", "failed", "error"]] as const)(
    "%s до готовности: таймерный расчёт возвращает резерв один раз, партнёру — plan.failed (причина — в проверке)",
    async (_imya, st, reason) => {
      const c = await company(10);
      const jobId = await accept(c, `t-${st}`);
      await m.sql`update trial_jobs set status = ${st} where id = ${jobId}`;
      expect(await rowsOf(jobId)).toEqual(RESERVED);   // статус поставлен, расчёта ещё не было
      expect(await L.limit.settleAll()).toBeGreaterThanOrEqual(1);
      await L.limit.settleAll();
      await expectRefunded(c, jobId);
      expect(await events(jobId)).toEqual([{ type: "plan.failed", reason }]);
    },
  );

  it("не закончилась — не считается: в очереди и в работе расчёт ничего не пишет (таймер тоже)", async () => {
    const c = await company(10);
    const a = await accept(c, "p-q");
    const b = await accept(c, "p-r");
    await lease(b);
    await L.limit.settleAll();
    expect(await L.settle.settleIfOn(L.dbMod.db(), sql`${a}`)).toBe(true);
    expect(await rowsOf(a)).toEqual(RESERVED);
    expect(await rowsOf(b)).toEqual(RESERVED);
    expect(await view(c)).toMatchObject({ remaining: 8, reserved: 2 });
  });

  // ── один итог на задание ──────────────────────────────────────────────────────────────────────
  it("после возврата позднее «готово» (гонка результата с отказом) расхода не добавляет: в журнале денег итог один — возврат (состояние искусственное, в бою done после отказа невозможен)", async () => {
    const c = await company(10);
    const jobId = await accept(c, "late-done");
    const f = await lease(jobId);
    expect(await L.worker.failJob({ ...f, code: "timeout", retryable: false })).toBe("failed");
    await m.sql`update trial_jobs set status = 'done', error_code = ${DONE_MARK} where id = ${jobId}`;
    expect(await L.settle.settleIfOn(L.dbMod.db(), sql`${jobId}`)).toBe(true);   // повторный расчёт молча отбрасывается (on conflict), а не падает: false = ошибка базы
    await L.limit.settleAll();
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
    expect(await m.balance(c)).toBe(10);
  });

  it("после списания срок тура не возвращает: done с отметкой → charge, потом expired и таймер — возврата в журнале нет, остаток 9 (состояние искусственное)", async () => {
    const c = await company(10);
    const jobId = await accept(c, "ch-then-exp");
    await m.sql`update trial_jobs set status = 'done', error_code = ${DONE_MARK} where id = ${jobId}`;
    await L.settle.settleIfOn(L.dbMod.db(), sql`${jobId}`);
    expect(await rowsOf(jobId)).toEqual(CHARGED);
    await m.sql`update trial_jobs set status = 'expired' where id = ${jobId}`;
    expect(await L.settle.settleIfOn(L.dbMod.db(), sql`${jobId}`)).toBe(true);   // повтор после истечения срока — без ошибки и без новой строки
    await L.limit.settleAll();
    await retention();
    expect(await rowsOf(jobId)).toEqual(CHARGED);
    expect(await m.balance(c)).toBe(9);
    expect(await view(c)).toMatchObject({ remaining: 9, reserved: 0 });
  });

  it("готово, но чтения не было (запись стенда, кэш) — это не законченная работа: возврат, причина в примечании строки", async () => {
    const c = await company(10);
    const jobId = await accept(c, "cache");
    await m.sql`update trial_jobs set status = 'done', error_code = ${DONE_MARK}, read_source = 'cache' where id = ${jobId}`;
    await L.settle.settleIfOn(L.dbMod.db(), sql`${jobId}`);
    await expectRefunded(c, jobId);
    expect((await m.sql`select note from partner_limit_ledger where job_id = ${jobId} and kind = 'refund'`)[0]!.note).toBe("cache");
  });

  // ── границы ────────────────────────────────────────────────────────────────────────────────────
  it("две задачи одной компании и соседняя: одна упала, одна готова — остаток 9, у соседа всё прежнее; возврат уходит в пакет компании", async () => {
    const a = await company(10);
    const b = await company(7);
    const bad = await accept(a, "two-bad");
    const good = await accept(a, "two-good");
    const other = await accept(b, "two-other");
    const f = await lease(bad);
    await L.worker.failJob({ ...f, code: "internal", retryable: false });
    await m.sql`update trial_jobs set status = 'done', error_code = ${DONE_MARK} where id = ${good}`;
    await L.settle.settleIfOn(L.dbMod.db(), sql`${good}`);
    expect(await rowsOf(bad)).toEqual(REFUNDED);
    expect(await rowsOf(good)).toEqual(CHARGED);
    expect(await m.balance(a)).toBe(9);
    expect(await view(a)).toMatchObject({ remaining: 9, total: 10, reserved: 0 });
    expect(await rowsOf(other)).toEqual(RESERVED);
    expect(await view(b)).toMatchObject({ remaining: 6, total: 7, reserved: 1 });
    const back = await m.sql`select count(*)::int as n from partner_limit_ledger where job_id = ${bad} and kind = 'refund' and partner_id = ${a}`;
    expect(back[0]!.n).toBe(1);
  });

  it("обычный /try (партнёра нет): сбой воркера журнал не трогает вовсе", async () => {
    const c = await company(10);
    await m.sql`insert into trial_jobs (id, status, input_mime, input_bytes, attempt, max_attempts, lease_token, lease_until)
      values ('lkm-job-np-w', 'running', 'image/png', 1, 1, 2, 'tok-np-w-0000000000000', now() + interval '10 minutes')`;
    expect(await L.worker.failJob({ id: "lkm-job-np-w", attempt: 1, leaseToken: "tok-np-w-0000000000000", code: "internal", retryable: false })).toBe("failed");
    expect(await m.sql`select 1 from partner_limit_ledger where job_id = 'lkm-job-np-w'`).toHaveLength(0);
    expect(await m.sql`select 1 from partner_webhook_outbox where job_id = 'lkm-job-np-w'`).toHaveLength(0);
    expect(await m.balance(c)).toBe(10);
  });

  it("задание без резерва (не принимали): сбой возврата не пишет — возвращать нечего", async () => {
    const c = await company(10);
    const jobId = await m.job(c, "norez", { status: "queued" });
    const f = await lease(jobId);
    expect(await L.worker.failJob({ ...f, code: "internal", retryable: false })).toBe("failed");
    expect(await rowsOf(jobId)).toEqual([]);
    expect(await m.balance(c)).toBe(10);
  });
});
