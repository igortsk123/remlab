import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { haveJobCols } from "./_usage-cols";

// Z177, зона З, шаг 4: отчёт для кабинета компании — только своя компания, роли (администратор, бухгалтер, агент), выгрузка, «нет входа — 401».
// На НАСТОЯЩЕЙ Postgres (TEST_DATABASE_URL); колонки зоны А — из схемы (095), тест их не создаёт и не снимает; настоящих распознаваний нет.

const URL = process.env.TEST_DATABASE_URL;
const P = "usgp-";
const A = P + "a", B = P + "b";
const NOW = new Date();
const OWN = "o".repeat(40);

let pg: postgresT.Sql;
let dbLock: TrialDbLock | undefined;
let emit: typeof import("@/lib/usage/emit");
let R: typeof import("@/lib/usage/partner-report");
let route: typeof import("@/app/api/usage/partner/route");
let lk: typeof import("@/lib/lk/session");
const id = { admin: 0, acc: 0, agent: 0, other: 0 };
let n = 0;
let HAVE = false;

describe.skipIf(!URL)("использование: отчёт компании (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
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
    emit = await import("@/lib/usage/emit"); R = await import("@/lib/usage/partner-report"); route = await import("@/app/api/usage/partner/route"); lk = await import("@/lib/lk/session");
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

  // колонки автора/канала/«теста» — из схемы (095 зоны А, 094 ветки a3); пока их нет в базе, тесты, которым они нужны, пропускаются
  const ix = (name: string, fn: () => Promise<void>) => it(name, async (c) => { if (!HAVE) return c.skip(); await fn(); });

  const staff = async (partner: string, email: string, role: string) => Number((await pg`insert into partner_staff (partner_id, email, role) values (${partner}, ${email}, ${role}) returning id`)[0]!.id);
  const job = async (jid: string, partner: string, st: number, status: string) => {
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, created_by_staff_id, source_channel, result_expires_at, finished_at)
      values (${jid}, ${status}, 'image/jpeg', 1, ${partner}, ${st}, 'lk', now() + interval '10 days', ${status === "done" ? new Date() : null})`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, 'reserve', -1, ${jid})`;
  };
  const get = (cookie: string | null, qs = "") =>
    route.GET(new Request(`https://x.test/api/usage/partner${qs}`, { headers: { "x-forwarded-for": `10.9.${++n % 250}.${(n >> 8) % 250}`, ...(cookie ? { cookie } : {}) } }));
  const cookieOf = (staffId: number) => `${lk.LK_COOKIE}=${lk.signLkToken(staffId, Date.now())!}`;

  beforeEach(async () => {
    if (!HAVE) return;   // без колонок 095 все тесты файла пропускаются, готовить нечего
    await clean();
    for (const p of [A, B]) await pg`insert into partners (id, name, mode) values (${p}, ${p}, 'live')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${A}, 'paid', 10)`;
    id.admin = await staff(A, "admin@a.example", "admin"); id.acc = await staff(A, "buh@a.example", "accountant");
    id.agent = await staff(A, "agent.one@a.example", "admin"); id.other = await staff(B, "other@b.example", "admin");
    await job(P + "j1", A, id.admin, "done"); await job(P + "j2", A, id.agent, "done"); await job(P + "j3", A, id.agent, "failed"); await job(P + "jb", B, id.other, "done");
    await emit.usageEvent("tour.published", { jobId: P + "j2", detail: { by: "ready" }, at: NOW });
    await emit.usageEvent("buyer.open", { jobId: P + "j2", sid: "sid-one-1234", channel: "buyer", at: NOW });
    await emit.usageEvent("buyer.open", { jobId: P + "jb", sid: "sid-bbb-1234", channel: "buyer", at: NOW });
    await emit.usageEvent("shop.click", { jobId: P + "jb", sid: "sid-bbb-1234", itemId: "secret-sku", detail: { host: "b.example" }, channel: "buyer", at: NOW });
  });

  ix("нет входа — 401; чужая компания в отчёт не попадает ни задания, ни товары, ни визиты", async () => {
    expect((await get(null)).status).toBe(401);
    const res = await get(cookieOf(id.admin));
    expect(res.status).toBe(200);
    const text = await res.text();
    const j = JSON.parse(text);
    expect(j.summary).toMatchObject({ created: 3, done: 2, failed: 1, published: 1, visits: 1 });
    expect(j.jobs.map((x: { id: string }) => x.id).sort()).toEqual([P + "j1", P + "j2", P + "j3"]);
    expect(text).not.toContain("secret-sku");
    expect(text).not.toContain("b.example");
    expect(text).not.toContain(P + "jb");
    expect(j.products).toEqual([]);
    expect(j.money).toMatchObject({ remaining: 7, reserved: 3, available: true });
    expect(j.days).toHaveLength(14);
    expect(j.jobs.find((x: { id: string }) => x.id === P + "j2")).toMatchObject({ agent: "agent.one", channel: "Кабинет", published: true, visits: 1, link: `/try/${P}j2/tour` });
  });

  ix("параметр «компания» не принимается; фильтр по сотруднику — только своей компании", async () => {
    const own = JSON.parse(await (await get(cookieOf(id.admin), `?partner=${B}`)).text());
    expect(own.summary.created).toBe(3);
    const mine = JSON.parse(await (await get(cookieOf(id.admin), `?agent=${id.agent}`)).text());
    expect(mine.summary.created).toBe(2); expect(mine.agentFilter).toBe(id.agent);
    const foreign = JSON.parse(await (await get(cookieOf(id.admin), `?agent=${id.other}`)).text());
    expect(foreign.agentFilter).toBeNull(); expect(foreign.summary.created).toBe(3);
  });

  ix("бухгалтер: итоги и по сотрудникам, списка заданий нет; выгрузка — по сотрудникам", async () => {
    const j = JSON.parse(await (await get(cookieOf(id.acc))).text());
    expect(j.role).toBe("accountant"); expect(j.jobs).toBeNull();
    expect(j.agents.map((a: { label: string }) => a.label).sort()).toEqual(["admin", "agent.one"]);
    expect(j.summary.created).toBe(3);
    const csv = await (await get(cookieOf(id.acc), "?format=csv")).text();
    expect(csv.split("\r\n")[0]).toContain("Автор");
    expect(csv).not.toContain(P + "j1");
  });

  ix("агент: только свои задания, остатка нет — «доступно»; чужих сотрудников в списке нет", async () => {
    const j = await R.buildPartnerUsage({ partnerId: A, staffId: id.agent, role: "agent" }, { agent: String(id.admin) });
    expect(j.summary.created).toBe(2);
    expect(j.jobs!.map((x) => x.id).sort()).toEqual([P + "j2", P + "j3"]);
    expect(j.money).toMatchObject({ remaining: null, available: true });
    expect(j.agentOptions).toEqual([]);
    expect(j.agentFilter).toBe(id.agent);
    expect(JSON.stringify(j)).not.toContain("admin@a.example");
  });

  ix("выгрузка заданий: заголовок, строки, текст-формулы обезврежены, окно 7 дней отсекает старое", async () => {
    await pg`update trial_jobs set created_at = now() - interval '20 days' where id = ${P + "j1"}`;
    const csv = await (await get(cookieOf(id.admin), "?format=csv&from=" + new Date(Date.now() - 6 * 86_400_000).toISOString().slice(0, 10))).text();
    const lines = csv.trim().split("\r\n");
    expect(lines[0]).toContain("Номер");
    expect(lines).toHaveLength(3);
    expect(csv).not.toContain(P + "j1");
    expect(R.usageCsv({ ...(await R.buildPartnerUsage({ partnerId: A, staffId: id.admin, role: "admin" }, {})), jobs: [{ id: "=cmd", createdAt: "x", agent: "+a", channel: "c", status: "s", expiresAt: null, published: false, visits: 0, shop: 0, link: null }] })).toContain("'=cmd;'+a");
  });
});
