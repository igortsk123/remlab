import { promises as fs } from "node:fs";
import path from "node:path";
import { sql } from "drizzle-orm";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { moneyDbUrl, openMoneyDb, type MoneyDb } from "./lk-money-fixture";

// Z4470 (доделка к Z4154, план Астры №065, ДЕНЬГИ): три случая, которые lk-money-refund-db.test.ts и lk-money-refund-extra-db.test.ts не проверяют (сами те файлы не меняем):
//   1. сбой расчёта ВНУТРИ failJob: расчёт идёт точкой сохранения (settleIfOn) — статус «failed» записывается, резерв остаётся без итога, сообщения нет; расчёт догоняет
//      таймерный settleAll ровно одним возвратом (повторно — ни строки, ни сообщения);
//   2. stale у задания «running» с ИСТЁКШЕЙ арендой (попытки есть, поэтому exhaustExpired его не берёт): уборка закрывает его старше суток с возвратом; моложе суток и с открытым
//      платным вызовом чтения (моложе 15 минут) — не закрывает; запоздавший результат/сбой/удар прежнего воркера после stale ничего не списывает и не возвращает второй раз;
//   3. гонка «истёк» раньше «списания»: результат воркера после истечения — lease_lost, итог один (возврат); и настоящая гонка двух транзакций — на каждое задание ровно один итог,
//      совпадающий со статусом (done → charge, expired → refund), никогда оба.
// Правило владельца TG 2000 (01.01): платим за ЗАКОНЧЕННУЮ планировку; ошибка или истечение до готовности = 0 рублей, резерв возвращён один раз, не дважды.
// Только тест: код lib и app не менялся. Значения и имена — из lib/partner-api/settle.ts (settleIfOn, settleSql), lib/partner-api/limit.ts (settleAll),
// lib/trial/repo-worker.ts (failJob, acceptResult, heartbeat, exhaustExpired), lib/trial/retention.ts (stale), lib/trial/read-calls.ts (CALL_LOST_AFTER_MS = 15 минут).
// Гоняется только при TEST_DATABASE_URL (пустая локальная), иначе пропускается. Заготовка — lk-money-fixture.ts (№061), как в lk-money-refund-db.test.ts.
const URL = moneyDbUrl();
const DIR = path.join(process.cwd(), ".vitest", `lk-money-race-${process.pid}`);
const HOUR = 3_600_000;
const TRIGGER = "z4470_boom";

type Lib = {
  limit: typeof import("@/lib/partner-api/limit");
  settle: typeof import("@/lib/partner-api/settle");
  worker: typeof import("@/lib/trial/repo-worker");
  retention: typeof import("@/lib/trial/retention");
  dbMod: typeof import("@/lib/db");
};
type Row = { kind: string; qty: number };

describe.skipIf(!URL)("возврат резерва: сбой расчёта, stale у running, гонка истечения и списания (real postgres)", () => {
  let m: MoneyDb;
  let L: Lib;
  let n = 0;
  const saved: Record<string, string | undefined> = {};

  const dropBoom = async () => {
    await m.sql.unsafe(`drop trigger if exists ${TRIGGER} on partner_limit_ledger`);
    await m.sql.unsafe(`drop function if exists ${TRIGGER}()`);
  };
  /** Сбой расчёта: возврат этого задания база отвергает (как будто расчёт упал), остальное пишется. */
  const breakRefund = async (jobId: string) => {
    await dropBoom();
    await m.sql.unsafe(`create function ${TRIGGER}() returns trigger language plpgsql as $f$ begin raise exception 'z4470 расчёт сломан' using errcode = 'P0001'; end $f$`);
    await m.sql.unsafe(`create trigger ${TRIGGER} before insert on partner_limit_ledger for each row when (NEW.kind = 'refund' and NEW.job_id = '${jobId}') execute function ${TRIGGER}()`);
  };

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
      await dropBoom();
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
    await dropBoom();
    await m.sql`delete from trial_jobs where id like 'lkm-job-%' and partner_id is null`;
    await m.wipe();
  });
  afterEach(async () => {
    await dropBoom();
    vi.restoreAllMocks();
  });

  const company = async (size: number): Promise<string> => {
    const id = await m.company(`x${++n}`, { mode: "live" });
    if (size > 0) await m.pack(id, { qty: size, kind: "paid" });
    return id;
  };
  /** Принять задание настоящим кодом: строка задания, резерв −1. `o.at` — когда принято (возраст задания). */
  const accept = async (partnerId: string, suffix: string, o: { at?: Date | string } = {}) => {
    const jobId = await m.job(partnerId, suffix, { status: "queued", at: o.at });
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
  const events = async (jobId: string) =>
    (await m.sql`select type, payload->>'reason' as reason from partner_webhook_outbox where job_id = ${jobId} and type like 'plan.%' order by id`) as unknown as { type: string; reason: string | null }[];
  const statusOf = async (jobId: string) => String((await m.sql`select status from trial_jobs where id = ${jobId}`)[0]!.status);
  const codeOf = async (jobId: string) => String((await m.sql`select error_code from trial_jobs where id = ${jobId}`)[0]!.error_code);
  const retention = () => L.dbMod.db().transaction((tx) => L.retention.trialRetention(tx, new Date(), process.env));
  const view = (partnerId: string) => L.limit.limitView(partnerId);
  /** Открытый платный вызов чтения у задания, открыт `agoMin` минут назад. */
  const openCall = async (jobId: string, agoMin: number, state: "sent" | "settled") => {
    await m.sql`insert into read_calls (id, job_id, path, state, opened_at) values (${`lkm-call-${jobId}`}, ${jobId}, 'api', ${state}, now() - make_interval(mins => ${agoMin}::int))`;
  };

  // ── 1. сбой расчёта внутри failJob ────────────────────────────────────────────────────────────
  it("сбой расчёта внутри failJob: статус «failed» записан, резерв без итога, сообщения нет; таймер догоняет одним возвратом, повтор — ничего", async () => {
    const err = vi.spyOn(console, "error").mockImplementation(() => undefined);
    const c = await company(10);
    const jobId = await accept(c, "boom");
    const f = await lease(jobId);
    await breakRefund(jobId);
    expect(await L.worker.failJob({ ...f, code: "internal", retryable: false })).toBe("failed");   // сбой расчёта сбой воркера не роняет и статус не откатывает
    expect(await statusOf(jobId)).toBe("failed");
    expect(await codeOf(jobId)).toBe("internal");
    expect(await rowsOf(jobId)).toEqual(RESERVED);             // возврата ещё нет: откатился ТОЛЬКО расчёт
    expect(await events(jobId)).toEqual([]);                    // и сообщение partner_webhook_outbox тоже (одна точка сохранения)
    expect(await m.balance(c)).toBe(9);
    expect(await view(c)).toMatchObject({ remaining: 9, reserved: 1 });
    expect(err).toHaveBeenCalledTimes(1);
    const line = String(err.mock.calls[0]?.[0]);
    expect(line).toContain("расчёт генерации не записан");
    expect(line).toMatch(/догонит таймер \(\w+( \w+)?\)$/);                 // в журнале только имя или код ошибки…
    expect(line).not.toContain("z4470");                        // …а не текст базы (в нём бывают куски запроса)
    expect(await L.settle.settleIfOn(L.dbMod.db(), sql`${jobId}`)).toBe(false);   // прямой повторный расчёт при сломанной базе — false, а не исключение
    expect(await rowsOf(jobId)).toEqual(RESERVED);

    await dropBoom();                                           // база снова в порядке — догоняет таймер
    expect(await L.limit.settleAll()).toBeGreaterThanOrEqual(1);
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
    expect(await events(jobId)).toEqual([{ type: "plan.failed", reason: "error" }]);
    expect(await m.balance(c)).toBe(10);
    expect(await view(c)).toMatchObject({ remaining: 10, reserved: 0 });
    await L.limit.settleAll();
    expect(await rowsOf(jobId)).toEqual(REFUNDED);             // второй прогон таймера — ни строки, ни сообщения
    expect(await events(jobId)).toEqual([{ type: "plan.failed", reason: "error" }]);
    expect(await m.balance(c)).toBe(10);
    expect(await L.settle.settleIfOn(L.dbMod.db(), sql`${jobId}`)).toBe(true);   // расчёт повторили вручную: молча отброшен (on conflict), а не ошибка базы
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
    expect(await L.worker.failJob({ ...f, code: "internal", retryable: false })).toBe("lease_lost");   // тот же сбой воркер прислал ещё раз: задание уже закрыто
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
  });

  it("сбой расчёта у одного задания не мешает соседнему: оно закрыто и возвращено сразу, остаток считается по двум", async () => {
    vi.spyOn(console, "error").mockImplementation(() => undefined);
    const c = await company(10);
    const bad = await accept(c, "boom-a");
    const good = await accept(c, "boom-b");
    const fa = await lease(bad);
    const fb = await lease(good);
    await breakRefund(bad);
    expect(await L.worker.failJob({ ...fa, code: "timeout", retryable: false })).toBe("failed");
    expect(await L.worker.failJob({ ...fb, code: "timeout", retryable: false })).toBe("failed");
    expect(await rowsOf(bad)).toEqual(RESERVED);
    expect(await rowsOf(good)).toEqual(REFUNDED);
    expect(await m.balance(c)).toBe(9);
    await dropBoom();
    await L.limit.settleAll();
    expect(await rowsOf(bad)).toEqual(REFUNDED);
    expect(await rowsOf(good)).toEqual(REFUNDED);
    expect(await m.balance(c)).toBe(10);
  });

  // ── 2. stale у running с истёкшей арендой ─────────────────────────────────────────────────────
  it("running с истёкшей арендой, попытки есть: exhaustExpired его не берёт; уборка старше суток — stale и один возврат; моложе суток — не трогает", async () => {
    const c = await company(10);
    const old = await accept(c, "h-old", { at: new Date(Date.now() - 25 * HOUR) });
    const young = await accept(c, "h-young", { at: new Date(Date.now() - 23 * HOUR) });
    await lease(old, { attempt: 1, max: 2, leaseSec: -60 });
    await lease(young, { attempt: 1, max: 2, leaseSec: -60 });
    await L.worker.exhaustExpired();
    expect(await statusOf(old)).toBe("running");                // попытки не кончились — это не lease_lost
    expect(await rowsOf(old)).toEqual(RESERVED);
    await retention();
    expect(await statusOf(old)).toBe("failed");
    expect(await codeOf(old)).toBe("stale");
    expect(await rowsOf(old)).toEqual(REFUNDED);                // возврат сразу, без таймера
    expect(await events(old)).toEqual([{ type: "plan.failed", reason: "error" }]);
    expect(await statusOf(young)).toBe("running");
    expect(await rowsOf(young)).toEqual(RESERVED);
    await retention();
    await L.limit.settleAll();
    expect(await rowsOf(old)).toEqual(REFUNDED);                // повтор уборки и таймера — возврат один
    expect(await events(old)).toHaveLength(1);
    expect(await rowsOf(young)).toEqual(RESERVED);
    expect(await m.balance(c)).toBe(9);                         // 10 − 2 резерва + 1 возврат
    expect(await view(c)).toMatchObject({ remaining: 9, reserved: 1 });
  });

  it("после stale прежний воркер шлёт результат, удар и сбой: всё отвергнуто (lease_lost / null), списания нет, второго возврата нет", async () => {
    const c = await company(10);
    const jobId = await accept(c, "late", { at: new Date(Date.now() - 26 * HOUR) });
    const f = await lease(jobId, { attempt: 1, max: 2, leaseSec: -60 });
    await retention();
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
    expect(await L.worker.acceptResult({ ...f, furniture: true }, `{"ok":true}`, "h-late")).toBe("lease_lost");
    expect(await L.worker.heartbeat({ ...f, stage: "read" } as never)).toBeNull();
    expect(await L.worker.failJob({ ...f, code: "internal", retryable: false })).toBe("lease_lost");
    await L.limit.settleAll();
    expect(await statusOf(jobId)).toBe("failed");
    expect(await codeOf(jobId)).toBe("stale");
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
    expect(await events(jobId)).toEqual([{ type: "plan.failed", reason: "error" }]);
    expect(await m.balance(c)).toBe(10);
  });

  it("running с истёкшей арендой, но платный вызов чтения открыт меньше 15 минут назад: не закрываем, резерв держится; старше 15 минут или уже закрытый — закрываем", async () => {
    const c = await company(10);
    const fresh = await accept(c, "call-fresh", { at: new Date(Date.now() - 30 * HOUR) });
    const lost = await accept(c, "call-lost", { at: new Date(Date.now() - 30 * HOUR) });
    const closed = await accept(c, "call-closed", { at: new Date(Date.now() - 30 * HOUR) });
    for (const id of [fresh, lost, closed]) await lease(id, { attempt: 1, max: 2, leaseSec: -60 });
    await openCall(fresh, 5, "sent");
    await openCall(lost, 20, "sent");
    await openCall(closed, 5, "settled");
    await retention();
    expect(await statusOf(fresh)).toBe("running");              // оплаченное чтение не теряем
    expect(await rowsOf(fresh)).toEqual(RESERVED);
    expect(await statusOf(lost)).toBe("failed");
    expect(await rowsOf(lost)).toEqual(REFUNDED);
    expect(await statusOf(closed)).toBe("failed");
    expect(await rowsOf(closed)).toEqual(REFUNDED);
    expect(await m.balance(c)).toBe(9);
    expect(await view(c)).toMatchObject({ remaining: 9, reserved: 1 });
    await m.sql`update read_calls set opened_at = now() - interval '20 minutes' where job_id = ${fresh}`;   // прошло время — вызов потерян, задание закрывается
    await retention();
    expect(await rowsOf(fresh)).toEqual(REFUNDED);
    expect(await m.balance(c)).toBe(10);
  });

  // ── 3. гонка «истёк» раньше «списания» ────────────────────────────────────────────────────────
  it("истёк раньше, чем пришёл результат: результат воркера — lease_lost, списания нет, итог один — возврат; сообщение одно (plan.failed, expired)", async () => {
    const c = await company(10);
    const jobId = await accept(c, "exp-first");
    const f = await lease(jobId, { leaseSec: 600 });
    await m.sql`update trial_jobs set status = 'expired' where id = ${jobId}`;   // срок вышел (кода, который ставит expired до готовности, в main нет — статус ставит тест)
    await L.limit.settleAll();
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
    expect(await L.worker.acceptResult({ ...f, furniture: true }, `{"ok":true}`, "h-exp")).toBe("lease_lost");
    await L.limit.settleAll();
    expect(await statusOf(jobId)).toBe("expired");
    expect(await rowsOf(jobId)).toEqual(REFUNDED);
    expect(await events(jobId)).toEqual([{ type: "plan.failed", reason: "expired" }]);
    expect(await m.balance(c)).toBe(10);
    expect(await view(c)).toMatchObject({ remaining: 10, reserved: 0 });
  });

  it("результат раньше, чем истёк срок: списание одно, позднее истечение статус «done» не трогает и возврата не пишет", async () => {
    const c = await company(10);
    const jobId = await accept(c, "done-first");
    const f = await lease(jobId, { leaseSec: 600 });
    expect(await L.worker.acceptResult({ ...f, furniture: true }, `{"ok":true}`, "h-done")).toBe("ok");
    expect(await rowsOf(jobId)).toEqual(CHARGED);
    const moved = await m.sql`update trial_jobs set status = 'expired' where id = ${jobId} and status in ('queued', 'running') returning id`;   // так истекает задание, не закончившееся
    expect(moved).toHaveLength(0);
    await L.limit.settleAll();
    await retention();
    expect(await statusOf(jobId)).toBe("done");
    expect(await rowsOf(jobId)).toEqual(CHARGED);
    expect(await m.balance(c)).toBe(9);
  });

  it("настоящая гонка: результат воркера и истечение срока одновременно, 8 заданий — у каждого ровно один итог, и он совпадает со статусом (done → charge, expired → refund)", async () => {
    const c = await company(20);
    const jobs: { id: string; attempt: number; leaseToken: string }[] = [];
    for (let i = 0; i < 8; i++) jobs.push(await lease(await accept(c, `race-${i}`), { leaseSec: 600 }));
    const res = await Promise.all(jobs.flatMap((f) => [
      L.worker.acceptResult({ ...f, furniture: true }, `{"ok":true}`, `h-${f.id}`),
      L.dbMod.db().transaction(async (tx) => {
        await tx.execute(sql`update trial_jobs set status = 'expired' where id = ${f.id} and status in ('queued', 'running')`);
        return L.settle.settleIfOn(tx, sql`${f.id}`);
      }),
    ]));
    for (const r of res) if (typeof r === "boolean") expect(r).toBe(true);   // повторный расчёт уже закрытого задания не ошибка (on conflict)
    await L.limit.settleAll();
    let charged = 0;
    for (const f of jobs) {
      const st = await statusOf(f.id);
      expect(["done", "expired"]).toContain(st);
      const rows = await rowsOf(f.id);
      expect(rows).toEqual(st === "done" ? CHARGED : REFUNDED);   // не оба и не ни одного
      if (st === "done") charged++;
    }
    const ev = await m.sql`select count(*)::int as n from partner_webhook_outbox where job_id like 'lkm-job-%' and partner_id = ${c} and type like 'plan.%'`;
    expect(Number(ev[0]!.n)).toBe(8);                            // сообщение итога одно на задание
    expect(await m.balance(c)).toBe(20 - 8 + (8 - charged));     // 8 резервов, возвращены все, кроме списанных
    expect(await view(c)).toMatchObject({ reserved: 0 });
  });
});
