import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { haveJobCols } from "./_usage-cols";

// Z177, зона З (по слову Astra, волна 2): задание прослеживается от сотрудника до списания ОДНОЙ цепочкой:
// сотрудник → задание (автор, канал) → событие (`usageEvent` сам берёт автора и канал у задания) → списание (журнал лимита) → отчёты и сверка.
// НАСТОЯЩАЯ Postgres (TEST_DATABASE_URL); колонки зоны А — из схемы (095), тест их не создаёт; распознавания не запускаются (задание вставляется строкой).

const URL = process.env.TEST_DATABASE_URL;
const P = "usgt-";
const CO = P + "co", OTHER = P + "ot";
const JOB = P + "job1", JOB2 = P + "job2";
const NOW = new Date();
const win = { from: new Date(NOW.getTime() - 7 * 86_400_000), to: new Date(NOW.getTime() + 3_600_000) };

let pg: postgresT.Sql;
let dbLock: TrialDbLock | undefined;
let emit: typeof import("@/lib/usage/emit");
let Q: typeof import("@/lib/usage/queries");
let REC: typeof import("@/lib/usage/reconcile");
let HAVE = false;

describe.skipIf(!URL)("использование: сквозная цепочка сотрудник → задание → событие → списание (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.USAGE_TZ = "Europe/London";
    delete (globalThis as { __remlabUsage?: unknown }).__remlabUsage;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    HAVE = await haveJobCols(pg);
    emit = await import("@/lib/usage/emit"); Q = await import("@/lib/usage/queries"); REC = await import("@/lib/usage/reconcile");
    await clean();
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from usage_events where job_id like ${P + "%"} or partner_id like ${P + "%"}`;
    await pg`delete from usage_daily where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("одно задание: сотрудник, канал, событие и списание сходятся в каждом отчёте", async (c) => {
    if (!HAVE) return c.skip();
    for (const id of [CO, OTHER]) await pg`insert into partners (id, name, mode) values (${id}, ${id}, 'live')`;
    const staff = Number((await pg`insert into partner_staff (partner_id, email, role) values (${CO}, ${P + "agent@x.example"}, 'admin') returning id`)[0]!.id);
    const mate = Number((await pg`insert into partner_staff (partner_id, email, role) values (${CO}, ${P + "mate@x.example"}, 'admin') returning id`)[0]!.id);
    // задание сотрудника: принято (резерв) → готово → опубликовано (событие) → расчёт (списание)
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, created_by_staff_id, source_channel, result_expires_at)
      values (${JOB}, 'queued', 'image/jpeg', 1, ${CO}, ${staff}, 'lk', now() + interval '10 days')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${CO}, 'reserve', -1, ${JOB})`;
    await pg`update trial_jobs set status = 'done', finished_at = now() where id = ${JOB}`;
    await emit.usageEvent("tour.published", { jobId: JOB, at: NOW, detail: { by: "ready" } });   // автор, канал, компанию берёт сам — у задания
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${CO}, 'charge', 0, ${JOB})`;
    // чужое задание коллеги той же компании и чужой компании — в цепочку не попадают
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, created_by_staff_id, source_channel, finished_at)
      values (${JOB2}, 'done', 'image/jpeg', 1, ${CO}, ${mate}, 'api', now())`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${CO}, 'reserve', -1, ${JOB2})`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${CO}, 'charge', 0, ${JOB2})`;
    await emit.usageEvent("intake.rejected", { partnerId: CO, staffId: staff, channel: "lk", why: "no_limit", at: NOW });   // отказ приёма (c2): задания нет
    expect(emit.usageStats.failed).toBe(0);

    // 1. событие несёт ту же цепочку, что и задание
    expect((await pg`select partner_id, staff_id, channel, job_id from usage_events where job_id = ${JOB}`)[0]).toMatchObject({ partner_id: CO, staff_id: staff, channel: "lk", job_id: JOB });
    expect((await pg`select partner_id, staff_id, channel, meta from usage_events where event = 'intake.rejected' and partner_id = ${CO}`)[0])
      .toMatchObject({ partner_id: CO, staff_id: staff, channel: "lk", meta: { why: "no_limit" } });
    // 2. вид задания: сотрудник и канал из задания, деньги из журнала лимита (один резерв и один расчёт)
    expect((await pg`select staff_id, channel, reserves, charges, refunds from usage_jobs_v where job_id = ${JOB}`)[0]).toMatchObject({ staff_id: staff, channel: "lk", reserves: 1, charges: 1, refunds: 0 });
    // 3. агент видит ровно это задание и ровно это списание; коллега — своё; компания — оба
    const mine = await Q.jobFacts({ partnerId: CO, staffId: staff, test: "real" }, win);
    expect(mine.map((j) => [j.id, j.staffId, j.channel, j.published])).toEqual([[JOB, staff, "lk", true]]);
    expect(await Q.moneyFacts({ partnerId: CO, staffId: staff, test: "real" }, win)).toMatchObject({ reserved: 1, used: 1, refunded: 0, open: 0 });
    expect((await Q.jobFacts({ partnerId: CO, test: "real" }, win)).map((j) => j.id).sort()).toEqual([JOB, JOB2]);
    expect(await Q.moneyFacts({ partnerId: CO, test: "real" }, win)).toMatchObject({ reserved: 2, used: 2 });
    expect((await Q.jobFacts({ partnerId: OTHER, test: "real" }, win)).length).toBe(0);
    // 4. строка по сотруднику в отчёте компании — те же числа
    const rows = Q.byAgent(await Q.jobFacts({ partnerId: CO, test: "real" }, win), await Q.staffLabels(CO));
    expect(rows.find((a) => a.staffId === staff)).toMatchObject({ created: 1, done: 1, published: 1 });
    expect(rows.find((a) => a.staffId === mate)).toMatchObject({ created: 1, done: 1, published: 0 });
    // 5. сверка «ЛК = Админ = API = БД» по цепочке чистая
    expect((await REC.reconcileUsage()).filter((f) => f.partnerId === CO)).toEqual([]);
  });
});
