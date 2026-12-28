import { promises as fs } from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z130 №8: ключ, выданный как тестовый, у партнёра в боевом режиме работает как боевой — в кабинете и в Админе он помечен (ничего не отзываем, без миграции).

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const SERVER_KEY = randomBytes(32).toString("base64");
const P = "lkpm-";

type Lib = {
  keys: typeof import("@/app/api/lk/keys/route");
  one: typeof import("@/app/api/lk/keys/[id]/route");
  hook: typeof import("@/app/api/lk/webhook/route");
  lk: typeof import("@/lib/lk/session");
  api: typeof import("@/lib/partner-api/keys");
  pred: typeof import("@/lib/admin/predely");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `192.0.2.${1 + Math.floor(Math.random() * 250)}`;
const hdr = (cookie: string | null, extra: Record<string, string> = {}) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra });
const list = (cookie: string | null) => L.keys.GET(new Request("https://x.test/api/lk/keys", { headers: cookie ? { cookie } : {} }));
const create = (cookie: string | null, body?: unknown, extra: Record<string, string> = {}) =>
  L.keys.POST(new Request("https://x.test/api/lk/keys", { method: "POST", headers: hdr(cookie, extra), body: JSON.stringify(body ?? {}) }));
const revoke = (cookie: string | null, id: string) =>
  L.one.DELETE(new Request(`https://x.test/api/lk/keys/${id}`, { method: "DELETE", headers: hdr(cookie) }), { params: Promise.resolve({ id }) });
const putUrl = (cookie: string | null, url: unknown) => L.hook.PUT(new Request("https://x.test/api/lk/webhook", { method: "PUT", headers: hdr(cookie), body: JSON.stringify({ url }) }));
const rotate = (cookie: string | null) => L.hook.POST(new Request("https://x.test/api/lk/webhook", { method: "POST", headers: hdr(cookie), body: "{}" }));

type Data = { keys: { id: string; label: string | null; hint: string | null; createdAt: string; active: boolean; testInLive: boolean }[]; webhook: { url: string | null; hasSecret: boolean; secretHint: string | null; secretAt: string | null; prevUntil: string | null } };
const data = async (cookie: string): Promise<Data> => (await list(cookie)).json() as Promise<Data>;

async function make(name: string, mode = "test"): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${name}, ${mode}, ${`${id}@lkpm-test.example`})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lkpm-test.example`}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}

describe.skipIf(!URL)("Z130 №8: пометка «боевой, выдан как тестовый» (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    process.env.PARTNER_SECRET_KEY = SERVER_KEY;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      keys: await import("@/app/api/lk/keys/route"),
      one: await import("@/app/api/lk/keys/[id]/route"),
      hook: await import("@/app/api/lk/webhook/route"),
      lk: await import("@/lib/lk/session"),
      api: await import("@/lib/partner-api/keys"),
      pred: await import("@/lib/admin/predely"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    delete process.env.PARTNER_SECRET_KEY;
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const mkKey = async (pid: string, kind: "live" | "test", active = true) => {
    const k = L.api.newApiKey(kind);
    await pg`insert into partner_keys (key_hash, partner_id, hint, active, scopes) values (${k.hash}, ${pid}, ${L.api.hintOf(k.key, 12)}, ${active}, ${["api"]})`;
    return k;
  };

  it("партнёр в live: тестовый действующий ключ помечен, боевой и отозванный тестовый — нет; ключ по-прежнему принимается (автоотзыва нет)", async () => {
    const a = await make("Перешёл", "live");
    const old = await mkKey(a.id, "test");
    await mkKey(a.id, "live");
    await mkKey(a.id, "test", false);
    const d = await data(a.cookie);
    expect(d.keys).toHaveLength(3);
    expect(d.keys.filter((k) => k.testInLive).map((k) => k.hint)).toEqual([L.api.hintOf(old.key, 12)]);
    expect((await L.api.partnerByApiKey(old.key))?.partnerId).toBe(a.id);
    const info = await L.pred.predelyInfo(a.id);
    expect(info).toMatchObject({ ok: true, activeKeys: 2, testKeysInLive: 1 });
  });

  it("партнёр в test: пометки нет ни в кабинете, ни в Админе; ключ без подсказки (старый) — без пометки", async () => {
    const a = await make("Тестовый", "test");
    await mkKey(a.id, "test");
    expect((await data(a.cookie)).keys.map((k) => k.testInLive)).toEqual([false]);
    expect(await L.pred.predelyInfo(a.id)).toMatchObject({ ok: true, testKeysInLive: 0 });
    const b = await make("Старый", "live");
    const k = L.api.newApiKey("test");
    await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${b.id}, ${["api"]})`;
    expect((await data(b.cookie)).keys.map((x) => x.testInLive)).toEqual([false]);
  });

  it("новый ключ после перехода в live — боевой, без пометки; перевод партнёра test → live ключи не трогает, пометка появляется сама", async () => {
    const a = await make("Переход", "test");
    const first = ((await (await create(a.cookie, { label: "тест" })).json()) as { key: string }).key;
    expect(first).toMatch(/^rl_test_/);
    await pg`update partners set mode = 'live' where id = ${a.id}`;
    const second = ((await (await create(a.cookie, { label: "бой" })).json()) as { key: string }).key;
    expect(second).toMatch(/^rl_live_/);
    const d = await data(a.cookie);
    expect(Object.fromEntries(d.keys.map((k) => [k.label, k.testInLive]))).toEqual({ "тест": true, "бой": false });
    expect((await L.api.partnerByApiKey(first))?.partnerId).toBe(a.id);
    expect(await L.pred.predelyInfo(a.id)).toMatchObject({ testKeysInLive: 1 });
  });
});
