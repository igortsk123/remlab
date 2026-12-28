import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Продление тура на 365 дней за 1 планировку из пакета (Z134, договор п. 3.4; владелец 25.12, TG 5551) на НАСТОЯЩЕЙ Postgres:
// кабинет `POST /api/lk/plans/{id}/extend` и API `POST /api/partner/v1/plans/{id}/extend`. Только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkex-";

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
  await pg`insert into partners (id, name, mode, email) values (${id}, ${name}, 'live', ${`${id}@lkex-test.example`})`;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', ${size}, 130)`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lkex-test.example`}, 'admin') returning id`;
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

describe.skipIf(!URL)("продление тура на 365 дней (real postgres)", () => {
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

  it("кабинет: продление спишет ровно 1 планировку, срок +365 дней от текущего конца, в журнале строка «extend» на это задание", async () => {
    const a = await make("Продлевает", 10);
    const j = await job(a.id, { days: 300 });
    const r = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(r.status).toBe(200);
    const body = (await r.json()) as { ok: boolean; expiresAt: string; remaining: number };
    expect(body).toMatchObject({ ok: true, remaining: 9 });
    expect(dayDiff(j.until, body.expiresAt)).toBe(365);   // от текущего конца (300 дней), не от «сейчас»
    expect(await balance(a.id)).toBe(9);
    const rows = await pg`select kind, qty, job_id from partner_limit_ledger where partner_id = ${a.id} and kind = 'extend'`;
    expect(rows).toEqual([expect.objectContaining({ kind: "extend", qty: -1, job_id: j.id })]);
    const [row] = await pg`select to_char(expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as e, to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as r from trial_jobs where id = ${j.id}`;
    expect(row).toEqual({ e: body.expiresAt, r: body.expiresAt });
  });

  it("двойной клик и повтор запроса: срок уже другой — 409 changed, второй раз ничего не списано", async () => {
    const a = await make("Дважды", 10);
    const j = await job(a.id);
    const [r1, r2] = await Promise.all([lkExtend(a.cookie, j.id, { expiresAt: j.until }), lkExtend(a.cookie, j.id, { expiresAt: j.until })]);
    expect([r1.status, r2.status].sort()).toEqual([200, 409]);
    expect(await balance(a.id)).toBe(9);
    expect((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${a.id} and kind = 'extend'`)[0]!.n).toBe(1);
  });

  it("нет планировок в пакете — 402 limit_exhausted с понятным кодом, срок и журнал не тронуты", async () => {
    const a = await make("Пустой", 1);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'reserve', -1, 'zzz-job')`;
    const j = await job(a.id);
    const r = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
    expect(r.status).toBe(402);
    expect(await r.json()).toEqual({ error: "limit_exhausted" });
    expect(await balance(a.id)).toBe(0);
    expect((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${a.id} and kind = 'extend'`)[0]!.n).toBe(0);
    const [row] = await pg`select to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as r from trial_jobs where id = ${j.id}`;
    expect(row!.r).toBe(j.until);
  });

  it("продлить нельзя: не готово, снято партнёром, срок уже вышел — 409 not_done; чужое и несуществующее — 404; без входа — 401", async () => {
    const a = await make("Границы", 10);
    const b = await make("Чужой", 10);
    const run = await job(a.id, { status: "running" });
    const rev = await job(a.id, { revoked: true });
    const old = await job(a.id, { days: -2 });
    for (const j of [run, rev, old]) {
      const r = await lkExtend(a.cookie, j.id, { expiresAt: j.until });
      expect(r.status, j.id).toBe(409);
      expect(await r.json()).toEqual({ error: "not_done" });
    }
    const foreign = await job(b.id);
    expect((await lkExtend(a.cookie, foreign.id, { expiresAt: foreign.until })).status).toBe(404);
    expect((await lkExtend(a.cookie, "n".repeat(22), { expiresAt: foreign.until })).status).toBe(404);
    expect((await lkExtend(null, foreign.id, { expiresAt: foreign.until })).status).toBe(401);
    expect((await lkExtend(a.cookie, run.id, {}, { origin: "https://evil.example" })).status).toBe(403);
    expect((await lkExtend(a.cookie, run.id, {})).status).toBe(400);   // без срока — «слепое» продление не принимаем
    expect(await balance(a.id)).toBe(10);
    expect(await balance(b.id)).toBe(10);
  });

  it("API: ключ партнёра, без тела — продлевает; со сроком — только если срок тот; чужой ключ — 404; без ключа — 401; мусор в теле — 400", async () => {
    const a = await make("Через API", 5);
    const b = await make("Другой", 5);
    const issue = async (pid: string) => {
      const k = L.keys.newApiKey("live");
      await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${pid}, ${["api"]})`;
      return k.key;
    };
    const ka = await issue(a.id);
    const kb = await issue(b.id);
    const j = await job(a.id, { days: 100 });
    expect((await apiExtend(null, j.id)).status).toBe(401);
    expect((await apiExtend(kb, j.id)).status).toBe(404);
    expect((await apiExtend(ka, j.id, "не json")).status).toBe(400);
    expect((await apiExtend(ka, j.id, JSON.stringify({ expiresAt: "завтра" }))).status).toBe(400);
    // DEF-2812-002: тело без срока, но с чужим содержимым, — 400 bad_body и ни одной списанной единицы (раньше продлевало и списывало)
    for (const junk of [{ foo: 1 }, { expires: j.until }, [], [j.until], 5, "x", null, { foo: 1, expiresAt: undefined }]) {
      const r = await apiExtend(ka, j.id, JSON.stringify(junk));
      expect(r.status, JSON.stringify(junk)).toBe(400);
      expect(((await r.json()) as { error: string }).error).toBe("bad_body");
    }
    expect(await balance(a.id)).toBe(5);
    expect(await pg`select 1 from partner_limit_ledger where job_id = ${j.id} and kind = 'extend'`).toHaveLength(0);   // строки «продление» нет
    const r = await apiExtend(ka, j.id, JSON.stringify({ expiresAt: j.until }));
    expect(r.status).toBe(200);
    const body = (await r.json()) as { expiresAt: string; remaining: number; extendedDays: number };
    expect(body).toMatchObject({ id: j.id, remaining: 4, extendedDays: 365 });
    expect(dayDiff(j.until, body.expiresAt)).toBe(365);
    const again = await apiExtend(ka, j.id, JSON.stringify({ expiresAt: j.until }));   // повтор того же запроса
    expect(again.status).toBe(409);
    expect(((await again.json()) as { error: string }).error).toBe("expires_changed");
    expect(await balance(a.id)).toBe(4);
    const noBody = await apiExtend(ka, j.id);   // без тела сразу после продления — повтор (Z130 №4): тот же срок, вторая планировка не списана
    expect(noBody.status).toBe(200);
    expect(((await noBody.json()) as { expiresAt: string }).expiresAt).toBe(body.expiresAt);
    expect(await balance(a.id)).toBe(4);
    await pg`update partner_limit_ledger set created_at = now() - interval '1 hour' where partner_id = ${a.id} and kind = 'extend'`;
    expect((await apiExtend(ka, j.id)).status).toBe(200);   // а спустя окно повтора — новое продление ещё на год
    expect(await balance(a.id)).toBe(3);
    expect((await apiExtend(ka, j.id, "{}")).status).toBe(200);   // пустой объект = без тела: сразу после продления это повтор (окно 120 с, replayed) — вторая единица не списывается
    expect(await balance(a.id)).toBe(3);
    await pg`update partner_limit_ledger set created_at = now() - interval '1 hour' where partner_id = ${a.id} and kind = 'extend'`;
    expect((await apiExtend(ka, j.id, "{}")).status).toBe(200);   // спустя окно «{}» продлевает, как и пустое тело: одна единица
    expect(await balance(a.id)).toBe(2);
  });

  it("последняя планировка: после продления остаток 0 — одно сообщение «пакет исчерпан»; остановленный партнёр — отказ", async () => {
    const a = await make("Последняя", 1);
    const j = await job(a.id);
    expect((await lkExtend(a.cookie, j.id, { expiresAt: j.until })).status).toBe(200);
    expect((await pg`select type from partner_webhook_outbox where partner_id = ${a.id} order by type`).map((x) => x.type)).toContain("limit.exhausted");
    const s = await make("Остановлен", 10);
    await pg`update partners set stopped = true where id = ${s.id}`;
    const js = await job(s.id);
    const r = await L.limit.extendTour(s.id, js.id);
    expect(r).toEqual({ ok: false, error: "stopped" });
    expect(await balance(s.id)).toBe(10);
  });

  it("список заданий: у готового есть canExtend и остаток пакета; у снятого и просроченного — нет", async () => {
    const a = await make("Список", 7);
    const ok = await job(a.id);
    const rev = await job(a.id, { revoked: true });
    const view = await L.plans.listPlans(a.id, { page: 1, filter: "all", q: "" });
    expect(view.remaining).toBe(7);
    expect(Object.fromEntries(view.items.map((x) => [x.id, x.canExtend]))).toEqual({ [ok.id]: true, [rev.id]: false });
  });
});
