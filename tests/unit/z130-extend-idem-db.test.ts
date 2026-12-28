import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z130 №4: повтор «продлить тур» без срока не списывает вторую планировку (Idempotency-Key и окно повтора), на НАСТОЯЩЕЙ Postgres. Только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkid-";

type Lib = {
  ext: typeof import("@/app/api/lk/plans/[id]/extend/route");
  papi: typeof import("@/app/api/partner/v1/plans/[id]/extend/route");
  lk: typeof import("@/lib/lk/session");
  keys: typeof import("@/lib/partner-api/keys");
  limit: typeof import("@/lib/partner-api/limit");
  plans: typeof import("@/lib/lk/plans");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

// адреса по порядку, не случайные: случайные иногда совпадают и делят счётчик частоты (как в lk-partner-login-db)
let ipSeq = 0;
const ip = () => `198.51.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const lkExtend = (cookie: string | null, id: string, body?: unknown, extra: Record<string, string> = {}) =>
  L.ext.POST(new Request(`https://x.test/api/lk/plans/${id}/extend`, {
    method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra }, body: JSON.stringify(body ?? {}),
  }), ctx(id));
const apiExtend = (key: string | null, id: string, body?: string) =>
  L.papi.POST(new Request(`https://x.test/api/partner/v1/plans/${id}/extend`, {
    method: "POST", headers: { "x-forwarded-for": ip(), ...(key ? { authorization: `Bearer ${key}` } : {}) }, ...(body === undefined ? {} : { body }),
  }), ctx(id));

async function make(name: string, size = 10): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${name}, 'live', ${`${id}@lkid-test.example`})`;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', ${size}, 130)`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lkid-test.example`}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}

/** Готовое задание: срок тура — через `days` дней от сейчас. */
async function job(partner: string, o: { status?: string; days?: number; revoked?: boolean } = {}): Promise<{ id: string; until: string }> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  const days = o.days ?? 300;
  const [r] = await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, created_at, result_expires_at, expires_at, partner_revoked_at)
    values (${id}, ${o.status ?? "done"}, 'image/png', 10, ${partner}, ${`ref-${n}`}, now() - interval '65 days', now() + ${days + " days"}::interval, now() + ${days + " days"}::interval, ${o.revoked ? pg`now()` : null})
    returning to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as until`;
  return { id, until: r!.until as string };
}
const dayDiff = (a: string, b: string) => Math.round((Date.parse(b) - Date.parse(a)) / 86400000);
const balance = async (id: string) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);


describe.skipIf(!URL)("Z130 №4: повтор продления тура не списывает вторую планировку (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      ext: await import("@/app/api/lk/plans/[id]/extend/route"),
      papi: await import("@/app/api/partner/v1/plans/[id]/extend/route"),
      lk: await import("@/lib/lk/session"),
      keys: await import("@/lib/partner-api/keys"),
      limit: await import("@/lib/partner-api/limit"),
      plans: await import("@/lib/lk/plans"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_webhook_outbox where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const issue = async (pid: string) => {
    const k = L.keys.newApiKey("live");
    await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${pid}, ${["api"]})`;
    return k.key;
  };
  const apiPost = (key: string, id: string, headers: Record<string, string> = {}, body?: string) =>
    L.papi.POST(new Request(`https://x.test/api/partner/v1/plans/${id}/extend`, {
      method: "POST", headers: { "x-forwarded-for": ip(), authorization: `Bearer ${key}`, ...headers }, ...(body === undefined ? {} : { body }),
    }), ctx(id));
  const extendRows = async (id: string) => Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${id} and kind = 'extend'`)[0]!.n);

  it("без срока и без ключа: повтор через секунду не списывает вторую планировку и отдаёт тот же срок", async () => {
    const a = await make("Повтор", 10);
    const k = await issue(a.id);
    const j = await job(a.id, { days: 100 });
    const r1 = await apiPost(k, j.id);
    expect(r1.status).toBe(200);
    const b1 = (await r1.json()) as { expiresAt: string; remaining: number; extendedDays: number };
    expect(b1.remaining).toBe(9);
    expect(dayDiff(j.until, b1.expiresAt)).toBe(365);
    const r2 = await apiPost(k, j.id);
    expect(r2.status).toBe(200);
    expect(await r2.json()).toEqual({ id: j.id, ...b1 });
    expect(await balance(a.id)).toBe(9);
    expect(await extendRows(a.id)).toBe(1);
  });

  it("одновременные повторы: десять запросов разом — одна планировка списана, срок +365 один раз", async () => {
    const a = await make("Гонка", 10);
    const k = await issue(a.id);
    const j = await job(a.id, { days: 100 });
    const rs = await Promise.all(Array.from({ length: 10 }, () => apiPost(k, j.id)));
    expect(rs.map((r) => r.status)).toEqual(Array(10).fill(200));
    expect(await balance(a.id)).toBe(9);
    expect(await extendRows(a.id)).toBe(1);
    const [row] = await pg`select to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as r from trial_jobs where id = ${j.id}`;
    expect(dayDiff(j.until, row!.r as string)).toBe(365);
  });

  it("после окна повтора — новое продление: ещё одна планировка и ещё +365 дней (окно не запрещает продлевать вообще)", async () => {
    const a = await make("После окна", 10);
    const k = await issue(a.id);
    const j = await job(a.id, { days: 100 });
    expect((await apiPost(k, j.id)).status).toBe(200);
    await pg`update partner_limit_ledger set created_at = now() - make_interval(secs => ${L.limit.EXTEND_REPLAY_SEC + 5}) where partner_id = ${a.id} and kind = 'extend'`;
    const r2 = await apiPost(k, j.id);
    expect(r2.status).toBe(200);
    expect(((await r2.json()) as { remaining: number }).remaining).toBe(8);
    expect(await extendRows(a.id)).toBe(2);
    const [row] = await pg`select to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as r from trial_jobs where id = ${j.id}`;
    expect(dayDiff(j.until, row!.r as string)).toBe(730);
  });

  it("Idempotency-Key: тот же ключ — тот же ответ, даже после окна; другой ключ на другой тур — отдельное списание; ключ с мусором — 400", async () => {
    const a = await make("Ключ", 10);
    const k = await issue(a.id);
    const j1 = await job(a.id, { days: 100 });
    const j2 = await job(a.id, { days: 100 });
    const h = { "idempotency-key": "req-2026-12-28.A:1" };
    const r1 = await apiPost(k, j1.id, h);
    expect(r1.status).toBe(200);
    await pg`update partner_limit_ledger set created_at = now() - interval '1 day' where partner_id = ${a.id} and kind = 'extend'`;
    const r2 = await apiPost(k, j1.id, h);
    expect(r2.status).toBe(200);
    expect(await r2.json()).toEqual(await r1.json());
    expect(await extendRows(a.id)).toBe(1);
    expect((await apiPost(k, j2.id, h)).status).toBe(200);                       // тот же ключ на ДРУГОЙ тур — это другое продление
    expect(await extendRows(a.id)).toBe(2);
    expect(await balance(a.id)).toBe(8);
    expect((await apiPost(k, j1.id, { "idempotency-key": "bad key!" })).status).toBe(400);
    expect((await apiPost(k, j1.id, { "idempotency-key": "x".repeat(65) })).status).toBe(400);
    expect(await balance(a.id)).toBe(8);
  });

  it("со сроком контракт прежний: повтор с тем же expiresAt — 409 expires_changed, ничего не списано; чужой партнёр с тем же ключом не получает чужой ответ", async () => {
    const a = await make("Срок", 10);
    const b = await make("Чужой", 10);
    const ka = await issue(a.id);
    const kb = await issue(b.id);
    const j = await job(a.id, { days: 100 });
    expect((await apiPost(ka, j.id, {}, JSON.stringify({ expiresAt: j.until }))).status).toBe(200);
    expect((await apiPost(ka, j.id, {}, JSON.stringify({ expiresAt: j.until }))).status).toBe(409);
    expect(await balance(a.id)).toBe(9);
    expect((await apiPost(kb, j.id, { "idempotency-key": "same" })).status).toBe(404);   // тур не его
    expect(await balance(b.id)).toBe(10);
  });

  it("нет планировок: 402 limit_exhausted и при повторе (ничего не списано, строки продления нет)", async () => {
    const a = await make("Пустой", 0);
    const k = await issue(a.id);
    const j = await job(a.id, { days: 100 });
    expect((await apiPost(k, j.id)).status).toBe(402);
    expect((await apiPost(k, j.id)).status).toBe(402);
    expect(await extendRows(a.id)).toBe(0);
  });
});
