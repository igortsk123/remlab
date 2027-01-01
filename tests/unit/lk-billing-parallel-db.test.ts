import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4010 (план Астры №958, «Деньги и исправления журнала»): последняя единица пакета не расходуется дважды — на НАСТОЯЩЕЙ Postgres.
// Что держим: (1) N одновременных приёмов на последнюю единицу → одно задание, остальные «limit_exhausted», остаток 0, а не минус;
// (2) один и тот же номер задания дважды → одна строка резерва; (3) пополнение и резерв вместе не теряют друг друга;
// (4) расчёт задания (charge/refund) при нескольких одновременных сверках — одна строка на задание, остаток не уходит ни в минус, ни в плюс;
// (5) чужой остаток резервом не блокируется. Тест только читает и пишет данные партнёров с именем «ЛБП …» и убирает их за собой.
// Чтобы гонка была настоящей, каждая транзакция приёма держит строку открытой ещё 120 мс после резерва (без блокировки партнёра остальные успевают прочитать старый остаток).
// Гоняется только при TEST_DATABASE_URL (ПУСТАЯ база), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const N = "ЛБП ";
const HOLD_MS = 120;
const POOL = 5;   // `db()` держит 5 соединений — больше одновременных приёмов не получится

type Lib = { limit: typeof import("@/lib/partner-api/limit"); db: typeof import("@/lib/db") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let seq = 0;

const sleep = (ms: number) => new Promise<void>((r) => setTimeout(r, ms));
const jobId = () => `lbp${String(++seq).padStart(5, "0")}${Math.random().toString(36).slice(2, 10)}`.slice(0, 22);

async function partner(id: string, units: number) {
  await pg`insert into partners (id, name, mode) values (${id}, ${N + id}, 'test')`;
  if (units > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${units})`;
}
const sum = async (id: string) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);
const count = async (id: string, kind: string) => Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${id} and kind = ${kind}`)[0]!.n);

/** Приём: резерв в своей транзакции (как `lib/partner-api/repo.ts`), транзакция открыта ещё HOLD_MS. */
const prinyat = (id: string, job: string = jobId()) =>
  L.db.db().transaction(async (tx) => {
    const r = await L.limit.reserve(tx, id, job);
    await sleep(HOLD_MS);
    return r;
  });

/** Задание партнёра с уже записанным резервом; `status` — как его закончил воркер. */
async function zadanie(id: string, status: "done" | "failed") {
  const job = jobId();
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, finished_at)
    values (${job}, ${status}, 'image/png', 10, ${id}, ${"ref-" + job}, now())`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${id}, 'reserve', -1, ${job})`;
  return job;
}

describe.skipIf(!URL)("деньги: последняя единица пакета (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = { limit: await import("@/lib/partner-api/limit"), db: await import("@/lib/db") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    const ids = (await pg`select id from partners where name like ${N + "%"}`).map((r) => r.id as string);
    if (!ids.length) return;
    await pg`delete from partner_webhook_outbox where partner_id = any(${ids})`;
    await pg`delete from partner_limit_ledger where partner_id = any(${ids})`;
    await pg`delete from trial_jobs where partner_id = any(${ids})`;
    await pg`delete from partners where id = any(${ids})`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("последняя единица: 5 приёмов одновременно — одно задание, четыре «limit_exhausted», остаток 0, а не минус (6 кругов подряд)", async () => {
    for (let round = 0; round < 6; round++) {
      const id = `lbp-last${round}`;
      await partner(id, 1);
      const res = await Promise.all(Array.from({ length: POOL }, () => prinyat(id)));
      expect(res.filter((r) => r.ok), `круг ${round}`).toHaveLength(1);
      expect(res.filter((r) => !r.ok).map((r) => (r.ok ? "" : r.error)), `круг ${round}`).toEqual(Array(POOL - 1).fill("limit_exhausted"));
      expect(await count(id, "reserve"), `круг ${round}`).toBe(1);
      expect(await sum(id), `круг ${round}`).toBe(0);
    }
  }, 60_000);

  it("осталось 3, приёмов 5 одновременно — ровно 3 задания, остаток 0", async () => {
    await partner("lbp-three", 3);
    const res = await Promise.all(Array.from({ length: POOL }, () => prinyat("lbp-three")));
    expect(res.filter((r) => r.ok)).toHaveLength(3);
    expect(res.filter((r) => !r.ok)).toHaveLength(2);
    expect(await count("lbp-three", "reserve")).toBe(3);
    expect(await sum("lbp-three")).toBe(0);
    const okRem = res.flatMap((r) => (r.ok ? [r.remaining] : [])).sort();
    expect(okRem).toEqual([0, 1, 2]);   // каждый видел свой остаток: без повторов и без «−1»
  }, 30_000);

  it("то же задание приняли дважды одновременно: единица списана один раз, вторая попытка отклонена, остаток не ниже нуля", async () => {
    await partner("lbp-same", 2);
    const job = jobId();
    const res = await Promise.allSettled([prinyat("lbp-same", job), prinyat("lbp-same", job)]);
    expect(res.filter((r) => r.status === "fulfilled" && r.value.ok)).toHaveLength(1);
    expect(res.filter((r) => r.status === "rejected")).toHaveLength(1);
    expect(await count("lbp-same", "reserve")).toBe(1);
    expect(await sum("lbp-same")).toBe(1);
  }, 30_000);

  it("остановленный партнёр не списывает (stopped), с нулём остатка — «limit_exhausted», журнал не меняется", async () => {
    await partner("lbp-stop", 1);
    await pg`update partners set stopped = true where id = 'lbp-stop'`;
    const r = await prinyat("lbp-stop");
    expect(r).toEqual({ ok: false, error: "stopped" });
    expect(await sum("lbp-stop")).toBe(1);
    await partner("lbp-zero", 0);
    expect(await prinyat("lbp-zero")).toEqual({ ok: false, error: "limit_exhausted" });
    expect(await count("lbp-zero", "reserve")).toBe(0);
  });

  it("два партнёра, по одной единице, одновременно — оба принимают (блокировка по партнёру, чужой остаток не трогаем)", async () => {
    await partner("lbp-x", 1);
    await partner("lbp-y", 1);
    const [a, b] = await Promise.all([prinyat("lbp-x"), prinyat("lbp-y")]);
    expect([a.ok, b.ok]).toEqual([true, true]);
    expect([await sum("lbp-x"), await sum("lbp-y")]).toEqual([0, 0]);
  });

  it("пополнение и приём вместе: на последнюю единицу пришло +5 — ничего не потеряно (1 + 5 − 1 = 5)", async () => {
    await partner("lbp-mix", 1);
    const [r, left] = await Promise.all([prinyat("lbp-mix"), L.limit.topup("lbp-mix", "test", 5)]);
    expect(r.ok).toBe(true);
    expect(left).toBeGreaterThanOrEqual(5);      // пополнение видит либо 6 (до приёма), либо 5 (после)
    expect(await count("lbp-mix", "test")).toBe(2);
    expect(await sum("lbp-mix")).toBe(5);        // было 1 + пополнение 5 − резерв 1
  }, 30_000);

  it("расчёт: «готово» и «не получилось» при 6 одновременных сверках — по одной строке charge/refund, остаток не в минус и не в плюс", async () => {
    await partner("lbp-set", 2);
    const done = await zadanie("lbp-set", "done");
    const failed = await zadanie("lbp-set", "failed");
    expect(await sum("lbp-set")).toBe(0);   // обе единицы в резерве
    const res = await Promise.allSettled(Array.from({ length: 6 }, () => L.limit.settleAll()));
    expect(res.filter((r) => r.status === "rejected")).toHaveLength(0);
    const rows = await pg`select job_id, kind, qty from partner_limit_ledger where partner_id = 'lbp-set' and kind in ('charge', 'refund') order by kind`;
    expect(rows.map((r) => [r.job_id, r.kind, r.qty])).toEqual([[done, "charge", 0], [failed, "refund", 1]]);
    expect(await sum("lbp-set")).toBe(1);   // готовое потрачено, неудавшееся вернулось
    expect((await pg`select count(*)::int as n from partner_webhook_outbox where partner_id = 'lbp-set' and type in ('plan.ready', 'plan.failed')`)[0]!.n).toBe(2);
    expect(await L.limit.settleAll()).toBe(0);   // повтор ничего не меняет
    expect(await sum("lbp-set")).toBe(1);
  }, 30_000);
});
