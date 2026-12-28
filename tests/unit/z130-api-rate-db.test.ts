import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z130 №5 на НАСТОЯЩЕЙ Postgres: ключ без своего порога тоже ограничен (600 за 10 минут на партнёра), свой порог от админа сильнее,
// неверный ключ запоминается (повтор не ходит в базу), «Выйти»/отзыв и остановка партнёра видны не позже срока памяти.
// Гоняется только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const P = "z130r-";

type Lib = {
  keys: typeof import("@/lib/partner-api/keys");
  http: typeof import("@/lib/partner-api/http");
  lim: typeof import("@/app/api/partner/v1/limit/route");
  rl: typeof import("@/lib/ratelimit");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let ip = 0;

const call = (key: string | null) =>
  L.lim.GET(new Request("http://app/api/partner/v1/limit", { headers: { "x-forwarded-for": `10.9.${Math.floor(++ip / 200)}.${ip % 200}`, ...(key ? { authorization: `Bearer ${key}` } : {}) } }));

async function partner(id: string, rate10?: number): Promise<string> {
  await pg`insert into partners (id, name, api_rate10) values (${id}, ${id}, ${rate10 ?? null})`;
  const k = L.keys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${id}, ${["api"]})`;
  return k.key;
}
/** Окно счётчика «за 10 минут» этого партнёра — выставить, сколько запросов в нём уже было. */
async function setUsed(id: string, n: number) {
  const start = L.rl.windowStart(Date.now(), 600);
  await pg`insert into rate_limits (key, window_start, count) values (${"partner-api:rate10:" + id}, ${start}, ${n}) on conflict (key, window_start) do update set count = ${n}`;
}

describe.skipIf(!URL)("Z130 №5: предел частоты рабочего ключа (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      keys: await import("@/lib/partner-api/keys"),
      http: await import("@/lib/partner-api/http"),
      lim: await import("@/app/api/partner/v1/limit/route"),
      rl: await import("@/lib/ratelimit"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from rate_limits where key like ${"partner-api:rate10:" + P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    L?.http.keyMiss.clear();
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("без своего порога: ключ работает, счётчик партнёра растёт; на 601-м запросе в окне — 429 с Retry-After; другой партнёр не затронут", async () => {
    const a = await partner(P + "a");
    const b = await partner(P + "b");
    expect((await call(a)).status).toBe(200);
    expect((await call(a)).status).toBe(200);
    const n = await pg`select count from rate_limits where key = ${"partner-api:rate10:" + P + "a"} order by window_start desc limit 1`;
    expect(Number(n[0]!.count)).toBe(2);
    await setUsed(P + "a", 600);                  // 600 уже было
    const over = await call(a);
    expect(over.status).toBe(429);
    expect(Number(over.headers.get("retry-after"))).toBeGreaterThan(0);
    expect((await call(b)).status).toBe(200);
  });

  it("свой порог админа сильнее умолчания: 3 за 10 минут → четвёртый запрос 429", async () => {
    const a = await partner(P + "c", 3);
    for (let i = 0; i < 3; i++) expect((await call(a)).status, String(i)).toBe(200);
    expect((await call(a)).status).toBe(429);
  });

  it("неверный ключ: 401; повтор того же не ходит в базу — ключ, заведённый «позже» в течение срока, ещё не принимается, после сброса памяти — принимается", async () => {
    await pg`insert into partners (id, name) values (${P + "d"}, ${P + "d"})`;
    const k = L.keys.newApiKey("test");
    expect((await call(k.key)).status).toBe(401);
    await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${P + "d"}, ${["api"]})`;
    expect((await call(k.key)).status).toBe(401);          // помнит: в базу не заглянул
    L.http.keyMiss.clear();
    expect((await call(k.key)).status).toBe(200);
  });

  it("настоящий ключ в память не попадает: отозванный и остановленный партнёр видны сразу (фраза «ключ отозван», потом «Возобновить» без ожидания)", async () => {
    const a = await partner(P + "e");
    expect((await call(a)).status).toBe(200);
    await pg`update partners set stopped = true where id = ${P + "e"}`;
    expect((await call(a)).status).toBe(200);   // Р2 (28.12): остановленная компания — чтение 200, изменение 403 company_stopped (лимит — чтение)
    expect(L.http.keyMiss.has(a)).toBe(false);
    await pg`update partners set stopped = false where id = ${P + "e"}`;
    expect((await call(a)).status).toBe(200);            // сразу, не через 30 с
    await pg`update partner_keys set active = false where partner_id = ${P + "e"}`;
    const r1 = await call(a);
    expect(r1.status).toBe(401);
    expect((await r1.json()).message).toMatch(/^ключ отозван/);
    expect(L.http.keyMiss.has(a)).toBe(false);
  });

  it("повторы неверных ключей с одного адреса по-прежнему считаются в лимит адреса (память не отключает защиту от перебора)", async () => {
    const bad = L.keys.newApiKey("test").key;
    const hdr = { "x-forwarded-for": "10.77.0.1", authorization: `Bearer ${bad}` };
    const start = L.rl.windowStart(Date.now(), 600);
    const keyName = "partner-api:ip:10.77.0.1";
    await pg`insert into rate_limits (key, window_start, count) values (${keyName}, ${start}, 600) on conflict (key, window_start) do update set count = 600`;
    const r = await L.lim.GET(new Request("http://app/api/partner/v1/limit", { headers: hdr }));
    expect(r.status).toBe(429);
    await pg`delete from rate_limits where key = ${keyName}`;
  });
});
