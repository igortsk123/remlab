import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { haveJobCols } from "./_usage-cols";

// Z177, зона З: журнал использования на НАСТОЯЩЕЙ Postgres — запись и дубли, пульс (больший побеждает), сводка по дням, задание (открыт ли тур, автор из
// колонок зоны А, если они есть), срок хранения, вид денег из журнала лимита. Только при TEST_DATABASE_URL. Настоящих распознаваний нет.

const URL = process.env.TEST_DATABASE_URL;
const P = "usgdb-";
const JOB = `${P}job-1`.padEnd(22, "x");
const JOB2 = `${P}job-2`.padEnd(22, "x");
const T0 = new Date("2026-12-28T12:00:00Z");

let pg: postgresT.Sql;
let dbLock: TrialDbLock | undefined;
let HAVE = false;
type Mods = { emit: typeof import("@/lib/usage/emit"); buyer: typeof import("@/lib/usage/buyer"); ret: typeof import("@/lib/usage/retention") };
let M: Mods;

describe.skipIf(!URL)("использование: журнал (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.USAGE_BUYER_TRACK = "all";
    delete (globalThis as { __remlabUsage?: unknown }).__remlabUsage;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    HAVE = await haveJobCols(pg);
    M = { emit: await import("@/lib/usage/emit"), buyer: await import("@/lib/usage/buyer"), ret: await import("@/lib/usage/retention") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    // Z177-q72: задание без партнёра пишет дневную строку с пустым partner_id — её по префиксу не поймать, а dayFacts суммирует по всем партнёрам
    // (usage-admin-db после этого файла видел «9 вместо 3»). Берём ключи (день по Лондону, событие, канал, тест) только из СВОИХ событий — до их удаления.
    await pg`delete from usage_daily d using (
        select distinct (at at time zone 'Europe/London')::date as day, event, coalesce(channel, '') as channel, is_test from usage_events
        where job_id like ${P + "%"} and coalesce(partner_id, '') = '') e
      where d.partner_id = '' and d.day = e.day and d.event = e.event and d.channel = e.channel and d.is_test = e.is_test`;
    await pg`delete from usage_events where job_id like ${P + "%"} or partner_id like ${P + "%"}`;
    await pg`delete from usage_daily where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  const job = async (id: string, o: { partner?: string | null; status?: string; revoked?: boolean; hash?: string | null; expires?: string } = {}) => {
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, edit_key_hash, partner_revoked_at, result_expires_at)
      values (${id}, ${o.status ?? "done"}, 'image/jpeg', 1, ${o.partner ?? null}, ${o.hash ?? null}, ${o.revoked ? new Date() : null}, now() + ${o.expires ?? "10 days"}::interval)`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const buy = (b: Record<string, unknown>, at = T0) =>
    M.buyer.recordBuyer(M.buyer.buyerIn.parse({ job: JOB, sid: "sidsidsid12345", ev: "open", ...b }), "Mozilla/5.0 (Linux; Android 14; Pixel 8) Mobile", at, { USAGE_BUYER_TRACK: "all" });
  const count = async (where = "true") => Number((await pg.unsafe(`select count(*)::int as n from usage_events where job_id like '${P}%' and ${where}`))[0]!.n);

  it("миграция 097 повторно применяется без ошибок; ограничения: событие, канал, устройство, номер визита", async () => {
    await pg.unsafe(await fs.readFile(path.join(process.cwd(), "db/init/097-usage.sql"), "utf8"));
    await expect(pg`insert into usage_events (event) values ('Bad Name')`).rejects.toThrow();
    await expect(pg`insert into usage_events (event, channel) values ('a.b', 'phone')`).rejects.toThrow();
    await expect(pg`insert into usage_events (event, device) values ('a.b', 'tv')`).rejects.toThrow();
    await expect(pg`insert into usage_events (event, sid) values ('a.b', 'short')`).rejects.toThrow();
  });

  it("запись из задания: компания, «тест», канал; дубль не пишется и в сводку не попадает; сводка по дням растёт", async () => {
    await pg`insert into partners (id, name) values (${P + "p"}, 'Тест') on conflict do nothing`;
    await job(JOB, { partner: P + "p" });
    await M.emit.usageEvent("tour.published", { jobId: JOB, detail: { by: "ready" }, at: T0 });
    await M.emit.usageEvent("buyer.open", { jobId: JOB, sid: "sidsidsid12345", channel: "buyer", at: T0 });
    await M.emit.usageEvent("buyer.open", { jobId: JOB, sid: "sidsidsid12345", channel: "buyer", at: T0 });
    expect(M.emit.usageStats.failed).toBe(0);
    const ev = await pg`select event, partner_id, is_test, meta from usage_events where job_id = ${JOB} order by id`;
    expect(ev.map((r) => r.event)).toEqual(["tour.published", "buyer.open"]);
    expect(ev[0]).toMatchObject({ partner_id: P + "p", is_test: false, meta: { by: "ready" } });
    const d = await pg`select event, n from usage_daily where partner_id = ${P + "p"} order by event`;
    expect(d.map((r) => [r.event, r.n])).toEqual([["buyer.open", 1], ["tour.published", 1]]);
  });

  it("пульс: одна строка на визит, большее значение побеждает, в сводку не входит", async () => {
    await job(JOB);
    const f = { jobId: JOB, sid: "sidsidsid12345", channel: "buyer" as const };
    for (const s of [60, 180, 120]) await M.emit.usageEvent("buyer.pulse", { ...f, detail: { activeSec: s }, at: T0 });
    const r = await pg`select meta from usage_events where job_id = ${JOB} and event = 'buyer.pulse'`;
    expect(r).toHaveLength(1);
    expect(r[0]!.meta).toEqual({ activeSec: 180 });
    expect(await pg`select 1 from usage_daily where event = 'buyer.pulse'`).toHaveLength(0);
  });

  it("ручка покупателя: открытый тур пишется; снятый, просроченный, чужой и несуществующий — нет; в строке нет User-Agent", async () => {
    await job(JOB); await job(JOB2, { revoked: true });
    expect(await buy({})).toBe("written");
    expect(await buy({ job: JOB2 })).toBe("skipped");
    expect(await buy({ job: "Z".repeat(22) })).toBe("skipped");
    await pg`update trial_jobs set result_expires_at = now() - interval '1 day' where id = ${JOB}`;
    expect(await buy({ ev: "view3d" })).toBe("skipped");
    expect(await count()).toBe(1);
    const row = (await pg`select to_jsonb(u) as j from usage_events u where job_id = ${JOB}`)[0]!.j as Record<string, unknown>;
    expect(row).toMatchObject({ event: "buyer.open", device: "mobile", channel: "buyer" });
    expect(JSON.stringify(row)).not.toMatch(/Mozilla|Pixel|Android/);
  });

  it("тур с ключом агента без подтверждения закрыт покупателю; с подтверждением (trial_rebuilds) — открыт", async () => {
    await job(JOB, { hash: "x".repeat(10) });
    expect(await buy({})).toBe("skipped");
    await pg`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, status, progress) values (${P + "rb"}, ${JOB}, ${P + "request1"}, '[]'::jsonb, 0, 'edit', 'done', '{"confirm": true}'::jsonb)`;
    expect(await buy({})).toBe("written");
  });

  it("автор и канал берутся из колонок зоны А (095), когда они есть; без них — пусто, запрос не падает", async (c) => {
    await pg`insert into partners (id, name) values (${P + "p"}, 'Тест') on conflict do nothing`;
    await job(JOB, { partner: P + "p" });
    await M.emit.usageEvent("tour.link_copied", { jobId: JOB, at: T0 });
    const first = (await pg`select staff_id, channel from usage_events where job_id = ${JOB}`)[0]!;
    if (!HAVE) { expect(first).toMatchObject({ staff_id: null, channel: null }); return c.skip(); }
    const sid = Number((await pg`insert into partner_staff (partner_id, email, role) values (${P + "p"}, ${P + "x@x.example"}, 'admin') returning id`)[0]!.id);   // настоящий сотрудник: у колонки внешний ключ
    await pg`update trial_jobs set created_by_staff_id = ${sid}, source_channel = 'lk' where id = ${JOB}`;
    await M.emit.usageEvent("tour.link_copied", { jobId: JOB, at: new Date(T0.getTime() + 120_000) });
    expect((await pg`select staff_id, channel from usage_events where job_id = ${JOB} order by id desc limit 1`)[0]).toMatchObject({ staff_id: sid, channel: "lk" });
    await pg`delete from usage_events where job_id = ${JOB}`; await pg`delete from trial_jobs where id = ${JOB}`; await pg`delete from partner_staff where partner_id = ${P + "p"}`;
  });

  it("срок хранения: старые события и сводка уходят из Postgres, свежие остаются", async () => {
    const day = (d: number) => new Date(T0.getTime() - d * 86_400_000);
    await M.emit.usageEvent("login.success", { partnerId: P + "a", at: day(400) });
    await M.emit.usageEvent("login.success", { partnerId: P + "a", at: day(10) });
    await M.emit.usageEvent("login.success", { partnerId: P + "a", at: day(800) });
    const r = await M.ret.purgeUsage(undefined, T0, {});
    expect(r.filter((x) => x.kind !== "usage_actions").map((x) => x.deleted).every((n) => n >= 1)).toBe(true);
    // Z149-s3: действия покупателя уходят через 90 дней (Postgres)
    const f = { jobId: JOB, channel: "buyer" as const, partnerId: P + "s", staffId: null, itemId: "sku-1" };
    await M.emit.usageEvent("product.open", { ...f, sid: "sidactions0001", at: new Date(T0.getTime() - 100 * 86_400_000) });
    await M.emit.usageEvent("product.open", { ...f, sid: "sidactions0002", at: new Date(T0.getTime() - 60 * 86_400_000) });
    const r2 = await M.ret.purgeUsage(undefined, T0, {});
    expect(r2.find((x) => x.kind === "usage_actions")).toMatchObject({ days: 90, deleted: 1 });
    expect(await pg`select 1 from usage_events where event = 'product.open' and item_id = 'sku-1' and sid like 'sidactions%'`).toHaveLength(1);
    expect(await pg`select 1 from usage_events where partner_id = ${P + "a"}`).toHaveLength(1);
    expect(await pg`select 1 from usage_daily where partner_id = ${P + "a"}`).toHaveLength(2);
  });

  it("суточная уборка зовёт purgeUsage: старые события уходят, запись в журнале уборки есть", async () => {
    const { runRetention } = await import("@/modules/retention/run");
    const old = new Date(T0.getTime() - 400 * 86_400_000);
    await M.emit.usageEvent("login.success", { partnerId: P + "r", at: old });
    await M.emit.usageEvent("login.success", { partnerId: P + "r", at: new Date() });
    const out = await runRetention(new Date());
    expect(out?.find((r) => r.kind === "usage_events")?.deleted).toBeGreaterThanOrEqual(1);
    expect(await pg`select 1 from usage_events where partner_id = ${P + "r"}`).toHaveLength(1);
    expect((await pg`select 1 from retention_runs where kind = 'usage_events'`).length).toBeGreaterThan(0);
  });

  it("вид денег: резервы, расчёты и возвраты по заданию — из журнала лимита", async () => {
    await pg`insert into partners (id, name) values (${P + "m"}, 'Деньги') on conflict do nothing`;
    for (const [kind, qty, id] of [["reserve", -1, "j1"], ["charge", 0, "j1"], ["reserve", -1, "j2"], ["refund", 1, "j2"], ["reserve", -1, "j3"]] as const)
      await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${P + "m"}, ${kind}, ${qty}, ${P + id})`;
    const v = await pg`select job_id, reserves, charges, refunds from usage_money_v where partner_id = ${P + "m"} order by job_id`;
    expect(v.map((r) => [r.job_id, r.reserves, r.charges, r.refunds])).toEqual([[P + "j1", 1, 1, 0], [P + "j2", 1, 0, 1], [P + "j3", 1, 0, 0]]);
  });
});
