import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { haveJobCols } from "./_usage-cols";

// Z177, зона З, шаг 3: запросы отчётов, область (компания/агент/тест) и сверка на НАСТОЯЩЕЙ Postgres. Только при TEST_DATABASE_URL.
// Колонки зоны А (`created_by_staff_id`, `source_channel`) и `is_test` берутся из схемы, тест их не создаёт и не снимает; настоящих распознаваний нет.

const URL = process.env.TEST_DATABASE_URL;
const P = "usgq-";
const A = P + "a", B = P + "b";
const NOW = new Date();
const win = { from: new Date(NOW.getTime() - 7 * 86_400_000), to: new Date(NOW.getTime() + 3_600_000) };

let pg: postgresT.Sql;
let dbLock: TrialDbLock | undefined;
let emit: typeof import("@/lib/usage/emit");
let Q: typeof import("@/lib/usage/queries");
let S: typeof import("@/lib/usage/scope");
let REC: typeof import("@/lib/usage/reconcile");
let staff1 = 0, staff2 = 0;
let HAVE = false;

describe.skipIf(!URL)("использование: запросы и сверка (real postgres)", () => {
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
    emit = await import("@/lib/usage/emit"); Q = await import("@/lib/usage/queries"); S = await import("@/lib/usage/scope"); REC = await import("@/lib/usage/reconcile");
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
    if (dbLock) {
      await clean();
    }
    await pg?.end();
    await dbLock?.release();
  });

  // колонки автора/канала/«теста» — из схемы (095 зоны А, 094 ветки a3); пока их нет в базе, тесты, которым они нужны, пропускаются
  const ix = (name: string, fn: () => Promise<void>) => it(name, async (c) => { if (!HAVE) return c.skip(); await fn(); });

  const job = async (id: string, partner: string | null, staff: number | null, status: string, o: { test?: boolean; channel?: string } = {}) => {
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, created_by_staff_id, source_channel, is_test, result_expires_at, finished_at)
      values (${id}, ${status}, 'image/jpeg', 1, ${partner}, ${staff}, ${o.channel ?? "lk"}, ${o.test ?? false}, now() + interval '10 days', ${status === "done" ? new Date() : null})`;
  };
  const led = (partner: string, jobId: string, kind: "reserve" | "charge" | "refund") =>
    pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, ${kind}, ${kind === "reserve" ? -1 : kind === "refund" ? 1 : 0}, ${jobId})`;
  const ev = (name: string, jobId: string, f: Record<string, unknown> = {}) => emit.usageEvent(name, { jobId, at: NOW, ...f });
  const buyer = { channel: "buyer" as const };

  beforeEach(async () => {
    if (!HAVE) return;   // без колонок 095 все тесты файла пропускаются, готовить нечего
    await clean();
    for (const id of [A, B]) await pg`insert into partners (id, name, mode) values (${id}, ${id}, 'live')`;
    staff1 = Number((await pg`insert into partner_staff (partner_id, email, role) values (${A}, ${"anna.agent@x.example"}, 'admin') returning id`)[0]!.id);
    staff2 = Number((await pg`insert into partner_staff (partner_id, email, role) values (${A}, ${"boris@x.example"}, 'admin') returning id`)[0]!.id);
    await job(P + "j1", A, staff1, "done"); await job(P + "j2", A, staff2, "failed"); await job(P + "j3", A, staff2, "done");
    await job(P + "jt", A, staff1, "done", { test: true }); await job(P + "jb", B, null, "done", { channel: "api" });
    await led(A, P + "j1", "reserve"); await led(A, P + "j1", "charge"); await led(A, P + "j2", "reserve"); await led(A, P + "j2", "refund");
    await led(A, P + "j3", "reserve"); await led(A, P + "jt", "reserve"); await led(A, P + "jt", "charge"); await led(B, P + "jb", "reserve"); await led(B, P + "jb", "charge");
    const j1 = P + "j1";
    await ev("tour.published", j1, { detail: { by: "confirm" } });
    await ev("buyer.open", j1, { sid: "sid-one-1234", ...buyer }); await ev("buyer.open", j1, { sid: "sid-two-1234", ...buyer, at: new Date(NOW.getTime() + 1000) });
    await ev("buyer.pulse", j1, { sid: "sid-one-1234", ...buyer, detail: { activeSec: 100 } }); await ev("buyer.pulse", j1, { sid: "sid-one-1234", ...buyer, detail: { activeSec: 200 } });
    await ev("buyer.room_view", j1, { sid: "sid-one-1234", roomKey: "kitchen", ...buyer }); await ev("buyer.room_view", j1, { sid: "sid-one-1234", roomKey: "bed", ...buyer });
    await ev("product.open", j1, { sid: "sid-one-1234", itemId: "sku1", ...buyer });
    await ev("shop.click", j1, { sid: "sid-one-1234", itemId: "sku1", detail: { host: "shop.example" }, ...buyer });
    await ev("buyer.open", P + "jb", { sid: "sid-bbb-1234", ...buyer });
    expect(emit.usageStats.failed).toBe(0);
  });

  const scopeA = (o: Partial<import("@/lib/usage/scope").Scope> = {}) => ({ partnerId: A, test: "real" as const, ...o });

  ix("область: компания видит только своё, без тестовых; агент — только своё; тестовые — отдельным переключателем", async () => {
    const all = await Q.jobFacts(scopeA(), win);
    expect(all.map((j) => j.id).sort()).toEqual([P + "j1", P + "j2", P + "j3"]);
    expect((await Q.jobFacts(scopeA({ staffId: staff2 }), win)).map((j) => j.id).sort()).toEqual([P + "j2", P + "j3"]);
    expect((await Q.jobFacts(scopeA({ test: "test" }), win)).map((j) => j.id)).toEqual([P + "jt"]);
    expect((await Q.jobFacts(scopeA({ test: "all" }), win)).length).toBe(4);
    expect((await Q.jobFacts({ partnerId: B, test: "real" }, win)).map((j) => [j.id, j.channel])).toEqual([[P + "jb", "api"]]);
    expect((await Q.visitFacts(scopeA(), win)).every((v) => v.jobId === P + "j1")).toBe(true);
    expect(await Q.jobFacts(scopeA(), { from: new Date(NOW.getTime() - 5 * 86_400_000), to: new Date(NOW.getTime() - 4 * 86_400_000) })).toEqual([]);
  });

  ix("сводка: создано, готово, ошибки, опубликовано, визиты и повторные, комнаты, активное время, доли", async () => {
    const jobs = await Q.jobFacts(scopeA(), win), visits = await Q.visitFacts(scopeA(), win);
    const s = Q.summarize(jobs, visits);
    expect(s).toMatchObject({ created: 3, done: 2, failed: 1, published: 1, refunded: 1, withVisit: 1, withShop: 1, visits: 2, repeatVisits: 1, rooms: 2, medianActiveSec: 200, fewData: true });
    expect(s.efficiency).toEqual({ published: 50, visited: 100, shop: 100 });
    const rows = Q.byAgent(jobs, await Q.staffLabels(A));
    expect(rows.find((r) => r.staffId === staff1)).toMatchObject({ label: "anna.agent", created: 1, done: 1, published: 1 });
    expect(rows.find((r) => r.staffId === staff2)).toMatchObject({ label: "boris", created: 2, done: 1, failed: 1, refunded: 1 });
  });

  ix("снятая ссылка не считается опубликованной; публикация после снятия — снова да", async () => {
    await ev("tour.revoked", P + "j1", { at: new Date(NOW.getTime() + 5000), detail: { reason: "partner" } });
    expect((await Q.jobFacts(scopeA(), win)).find((j) => j.id === P + "j1")!.published).toBe(false);
    await ev("tour.published", P + "j1", { at: new Date(NOW.getTime() + 9000), detail: { by: "ready" } });
    expect((await Q.jobFacts(scopeA(), win)).find((j) => j.id === P + "j1")!.published).toBe(true);
  });

  ix("деньги — из журнала лимита; товары — открытия, переходы и домены; 14 дней — созданные и визиты", async () => {
    expect(await Q.moneyFacts(scopeA(), win)).toEqual({ reserved: 3, used: 1, refunded: 1, open: 1 });
    expect(await Q.productFacts(scopeA(), win)).toEqual([{ itemId: "sku1", opens: 1, clicks: 1, replaces: 0, replacedAway: 0, hosts: ["shop.example"] }]);
    const days = await Q.dayFacts(scopeA(), NOW, "Europe/London");
    expect(days).toHaveLength(14);
    expect(days.at(-1)).toMatchObject({ created: 3, visits: 2 });
    expect(days.slice(0, 13).every((d) => d.created === 0 && d.visits === 0)).toBe(true);
    expect((await Q.dayFacts({ partnerId: B, test: "real" }, NOW, "Europe/London")).at(-1)).toMatchObject({ created: 1, visits: 1 });
  });

  ix("сверка: на хороших данных — пусто; подложенные расхождения находятся по имени проверки", async () => {
    const mine = async () => (await REC.reconcileUsage()).filter((f) => f.partnerId?.startsWith(P) || f.jobId?.startsWith(P));
    expect(await mine()).toEqual([]);
    await led(A, P + "ghost", "reserve");                                                              // резерв без задания
    await led(A, P + "orphan", "charge");                                                              // расчёт без резерва
    await ev("tour.published", P + "j2", { detail: { by: "ready" }, at: new Date(NOW.getTime() + 2000) });   // публикация упавшего задания
    await pg`update trial_jobs set finished_at = now() - interval '5 days' where id = ${P + "j3"}`;     // резерв висит после конца задания
    await pg`delete from usage_daily where partner_id = ${A} and event = 'buyer.room_view'`;            // сводка потеряла строку
    await job(P + "j9", A, staff1, "done");                                                             // задание компании без резерва
    const got = await mine();
    expect(new Set(got.map((f) => f.check))).toEqual(new Set(["reserve_without_job", "settle_without_reserve", "published_not_done", "reserve_not_settled", "daily_mismatch", "job_without_reserve"]));
    expect(got.find((f) => f.check === "reserve_not_settled")!.jobId).toBe(P + "j3");
  });

  it("windowOf: по умолчанию 30 дней, не больше 92, перепутанные даты — сутки; scopeOf: агент ограничен собой", () => {
    const now = new Date("2026-12-28T12:00:00Z");
    const d = S.windowOf(null, null, now);
    expect(Math.round((d.to.getTime() - d.from.getTime()) / 86_400_000)).toBe(30);
    const long = S.windowOf("2020-01-01", "2026-12-28", now);
    expect(Math.round((long.to.getTime() - long.from.getTime()) / 86_400_000)).toBe(92);
    const bad = S.windowOf("2026-12-20", "2026-12-10", now);
    expect(bad.to.getTime() - bad.from.getTime()).toBe(86_400_000);
    expect(S.scopeOf({ partnerId: "p", staffId: 4, role: "agent" }, 9)).toMatchObject({ partnerId: "p", staffId: 4 });
    expect(S.scopeOf({ partnerId: "p", staffId: 4, role: "admin" })).toMatchObject({ partnerId: "p", staffId: undefined });
    expect(S.scopeOf({ partnerId: "p", staffId: 4, role: "admin" }, 9)).toMatchObject({ staffId: 9 });
  });
});
