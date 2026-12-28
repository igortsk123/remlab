import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z130 №9 на НАСТОЯЩЕЙ Postgres: у вошедшего в «Админ» выгрузка и списки не безлимитны (11-я выгрузка за 10 минут и 61-й запрос списка за минуту — 429),
// а не вошедшему ручка по-прежнему «нет такой» (404) и счётчик ему не считается. Гоняется только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const IP = "10.55.0.7";
const ACTOR_PHONE = "79005550101";

type Lib = {
  exp: typeof import("@/app/api/admin/uploads/export/route");
  scheta: typeof import("@/app/api/admin/scheta/route");
  session: typeof import("@/lib/admin/session");
  phone: typeof import("@/lib/lk/phone");
  rl: typeof import("@/lib/ratelimit");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const cookie = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now(), process.env, ACTOR_PHONE)!}`;
const req = (url: string, withCookie = true) => new Request(`https://x.test${url}`, { headers: { "x-forwarded-for": IP, ...(withCookie ? { cookie: cookie() } : {}) } });

describe.skipIf(!URL)("Z130 №9: частота ручек Админа (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      exp: await import("@/app/api/admin/uploads/export/route"),
      scheta: await import("@/app/api/admin/scheta/route"),
      session: await import("@/lib/admin/session"),
      phone: await import("@/lib/lk/phone"),
      rl: await import("@/lib/ratelimit"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like ${"admin%:ip:" + IP}`;
    await pg`delete from admin_audit_log where action = 'uploads.export' and actor = ${L?.phone.maskPhone(ACTOR_PHONE) ?? ""}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("выгрузка: 10 за 10 минут можно, 11-я — 429 с Retry-After; журнал выгрузки пишет «кто»", async () => {
    for (let i = 0; i < 10; i++) expect((await L.exp.GET(req("/api/admin/uploads/export"))).status, String(i)).toBe(200);
    const over = await L.exp.GET(req("/api/admin/uploads/export"));
    expect(over.status).toBe(429);
    expect(Number(over.headers.get("retry-after"))).toBeGreaterThan(0);
    expect((await pg`select count(*)::int as n from admin_audit_log where action = 'uploads.export' and actor = ${L.phone.maskPhone(ACTOR_PHONE)}`)[0]!.n).toBe(10);
  });

  it("не вошедшему — 404, и счётчик ему не набивается (чужой не может закрыть выгрузку владельцу)", async () => {
    for (let i = 0; i < 15; i++) expect((await L.exp.GET(req("/api/admin/uploads/export", false))).status).toBe(404);
    expect((await pg`select count(*)::int as n from rate_limits where key = ${"admin-export:ip:" + IP}`)[0]!.n).toBe(0);
    expect((await L.exp.GET(req("/api/admin/uploads/export"))).status).toBe(200);
  });

  it("список счетов: 60 запросов в минуту можно, 61-й — 429", async () => {
    const start = L.rl.windowStart(Date.now(), 60);
    await pg`insert into rate_limits (key, window_start, count) values (${"admin:ip:" + IP}, ${start}, 60) on conflict (key, window_start) do update set count = 60`;
    const r = await L.scheta.GET(req("/api/admin/scheta"));
    expect(r.status).toBe(429);
  });
});
