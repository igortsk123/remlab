import { promises as fs } from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Секрет подписи» кабинета партнёра на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, правка 4 владельца, TG 5225): ключи сайта (виден один раз, в базе — хеш,
// отозванный не принимается, чужой — 404, не больше десяти) и адрес/секрет для сообщений о готовности (секрет один раз; смена — прежний ещё 24 ч;
// закрытые адреса — отказ). Только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const SERVER_KEY = randomBytes(32).toString("base64");
const P = "lkky-";

type Lib = {
  keys: typeof import("@/app/api/lk/keys/route");
  one: typeof import("@/app/api/lk/keys/[id]/route");
  hook: typeof import("@/app/api/lk/webhook/route");
  lk: typeof import("@/lib/lk/session");
  api: typeof import("@/lib/partner-api/keys");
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

type Data = { keys: { id: string; label: string | null; hint: string | null; createdAt: string; active: boolean }[]; webhook: { url: string | null; hasSecret: boolean; secretHint: string | null; secretAt: string | null; prevUntil: string | null } };
const data = async (cookie: string): Promise<Data> => (await list(cookie)).json() as Promise<Data>;

async function make(name: string, mode = "test"): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${name}, ${mode}, ${`${id}@lkky-test.example`})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lkky-test.example`}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}

describe.skipIf(!URL)("кабинет партнёра: секрет подписи и ключи сайта (real postgres)", () => {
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

  it("нет входа — 401, чужой Origin — 403; список пуст", async () => {
    const a = await make("А");
    expect((await list(null)).status).toBe(401);
    expect((await create(null, { label: "x" })).status).toBe(401);
    expect((await create(a.cookie, { label: "x" }, { origin: "https://evil.example" })).status).toBe(403);
    expect((await putUrl(a.cookie, "https://example.com/h")).status).toBe(200);
    expect(await data(a.cookie)).toMatchObject({ keys: [] });
  });

  it("ключ: виден один раз, в базе только хеш, сайт им входит; в списке самого ключа нет; вид — по режиму партнёра", async () => {
    const a = await make("А", "live");
    const r = await create(a.cookie, { label: "Сайт боевой" });
    expect(r.status).toBe(200);
    const { key } = (await r.json()) as { key: string };
    expect(key).toMatch(/^rl_live_/);
    const rows = await pg`select key_hash, scopes, active from partner_keys where partner_id = ${a.id}`;
    expect(rows).toHaveLength(1);
    expect(rows[0]!.key_hash).toBe(L.api.apiKeyHash(key));
    expect(rows[0]!.scopes).toEqual(["api"]);
    const txt = await (await list(a.cookie)).text();
    expect(txt).not.toContain(key);
    expect(txt).not.toContain(L.api.apiKeyHash(key));
    expect(JSON.parse(txt).keys[0]).toMatchObject({ label: "Сайт боевой", active: true });
    expect((await L.api.partnerByApiKey(key))?.partnerId).toBe(a.id);
    const t = await make("Т", "test");
    expect(((await (await create(t.cookie, {})).json()) as { key: string }).key).toMatch(/^rl_test_/);
    expect((await data(t.cookie)).keys[0]!.label).toBeNull();   // без названия: экран назовёт «Ключ от 24.12, 19:32»
  });


  it("список: у ключа видны начало и конец (середины нет нигде), действующие сверху, отозванные ниже; у секрета — подсказка и время выдачи, после смены — новая", async () => {
    const a = await make("А", "live");
    const k1 = ((await (await create(a.cookie, { label: "первый" })).json()) as { key: string }).key;
    const k2 = ((await (await create(a.cookie, {})).json()) as { key: string }).key;
    const d0 = await data(a.cookie);
    const first = d0.keys.find((k) => k.label === "первый")!;
    expect(first.hint).toBe(`${k1.slice(0, 12)}…${k1.slice(-4)}`);
    expect(d0.keys.find((k) => k.label === null)!.hint).toBe(`${k2.slice(0, 12)}…${k2.slice(-4)}`);   // без названия — null: экран назовёт по дате
    expect((await pg`select hint from partner_keys where partner_id = ${a.id} and key_hash = ${L.api.apiKeyHash(k1)}`)[0]!.hint).not.toContain(k1.slice(12, -4));
    expect((await revoke(a.cookie, first.id)).status).toBe(200);
    const d1 = await data(a.cookie);
    expect(d1.keys.map((k) => k.active)).toEqual([true, false]);
    expect(d1.keys[1]!.label).toBe("первый");
    const txt = JSON.stringify(d1);
    expect(txt).not.toContain(k1);
    expect(txt).not.toContain(k2);

    expect(d1.webhook).toMatchObject({ secretHint: null, secretAt: null });
    const s1 = ((await (await putUrl(a.cookie, "https://example.com/remlab/webhook")).json()) as { secret: string }).secret;
    const d2 = await data(a.cookie);
    expect(d2.webhook.secretHint).toBe(`${s1.slice(0, 10)}…${s1.slice(-4)}`);
    expect(Math.abs(Date.now() - Date.parse(d2.webhook.secretAt!))).toBeLessThan(60_000);
    expect(JSON.stringify(d2)).not.toContain(s1);
    const s2 = ((await (await rotate(a.cookie)).json()) as { secret: string }).secret;
    expect((await data(a.cookie)).webhook.secretHint).toBe(`${s2.slice(0, 10)}…${s2.slice(-4)}`);
  });

  it("кривое название — 400 и ничего не создано; больше десяти действующих — 409; отзыв освобождает место", async () => {
    const a = await make("А");
    expect((await create(a.cookie, { label: "<b>" })).status).toBe(400);
    expect((await data(a.cookie)).keys).toHaveLength(0);
    for (let i = 0; i < 10; i++) expect((await create(a.cookie, { label: `k${i}` })).status).toBe(200);
    expect((await create(a.cookie, { label: "лишний" })).status).toBe(409);
    const first = (await data(a.cookie)).keys[0]!;
    expect((await revoke(a.cookie, first.id)).status).toBe(200);
    expect((await create(a.cookie, { label: "после отзыва" })).status).toBe(200);
  });

  it("отозванный ключ не принимается; чужой, несуществующий и повторный отзыв — одинаково 404", async () => {
    const a = await make("А");
    const b = await make("Б");
    const { key } = (await (await create(a.cookie, { label: "x" })).json()) as { key: string };
    const id = (await data(a.cookie)).keys[0]!.id;
    expect((await revoke(b.cookie, id)).status).toBe(404);
    expect((await L.api.partnerByApiKey(key))?.partnerId).toBe(a.id);
    expect((await revoke(a.cookie, "0".repeat(16))).status).toBe(404);
    expect((await revoke(a.cookie, "../etc")).status).toBe(404);
    expect((await revoke(a.cookie, id)).status).toBe(200);
    expect(await L.api.partnerByApiKey(key)).toBeNull();
    expect((await revoke(a.cookie, id)).status).toBe(404);
    expect((await data(a.cookie)).keys[0]).toMatchObject({ active: false });
    expect((await data(b.cookie)).keys).toHaveLength(0);
  });

  it("ключи отчёта застройщика (право report) в список и отзыв не попадают", async () => {
    const a = await make("А");
    const old = L.api.newApiKey("live");
    await pg`insert into partner_keys (key_hash, partner_id, label, scopes) values (${old.hash}, ${a.id}, 'отчёт', array['report'])`;
    expect((await data(a.cookie)).keys).toHaveLength(0);
    expect((await revoke(a.cookie, old.hash.slice(0, 16))).status).toBe(404);
    expect((await pg`select active from partner_keys where key_hash = ${old.hash}`)[0]!.active).toBe(true);
  });

  it("адрес и секрет: первый адрес выдаёт секрет один раз (в базе шифр), смена адреса секрет не трогает, смена секрета — новый, прежний ещё 24 ч", async () => {
    const a = await make("А");
    expect(await data(a.cookie)).toMatchObject({ webhook: { url: null, hasSecret: false, prevUntil: null } });
    expect((await rotate(a.cookie)).status).toBe(409);
    const r1 = await putUrl(a.cookie, "https://example.com/remlab/webhook");
    const s1 = ((await r1.json()) as { secret: string }).secret;
    expect(s1).toMatch(/^whsec_/);
    const [row1] = await pg`select webhook_secret_enc as enc from partners where id = ${a.id}`;
    expect(row1!.enc).not.toContain(s1);
    expect(await data(a.cookie)).toMatchObject({ webhook: { url: "https://example.com/remlab/webhook", hasSecret: true, prevUntil: null } });
    const txt = await (await list(a.cookie)).text();
    expect(txt).not.toContain(s1);
    const r2 = await putUrl(a.cookie, "https://example.org/other");
    expect(await r2.json()).toEqual({ ok: true });
    expect((await pg`select webhook_secret_enc as enc from partners where id = ${a.id}`)[0]!.enc).toBe(row1!.enc);
    const r3 = await rotate(a.cookie);
    const s2 = ((await r3.json()) as { secret: string }).secret;
    expect(s2).toMatch(/^whsec_/);
    expect(s2).not.toBe(s1);
    const d = await data(a.cookie);
    expect(d.webhook.url).toBe("https://example.org/other");
    expect(Date.parse(d.webhook.prevUntil!)).toBeGreaterThan(Date.now() + 23 * 3600_000);
    expect((await pg`select webhook_secret_prev_enc as p from partners where id = ${a.id}`)[0]!.p).toBe(row1!.enc);
  });

  it("закрытые и негодные адреса — 400 и ничего не меняется; пусто — адрес убран (секрет остаётся)", async () => {
    const a = await make("А");
    for (const bad of ["http://example.com/x", "https://127.0.0.1/x", "https://10.0.0.5/x", "https://localhost/x", "ftp://example.com", 5]) {
      expect((await putUrl(a.cookie, bad)).status, String(bad)).toBe(400);
    }
    expect(await data(a.cookie)).toMatchObject({ webhook: { url: null, hasSecret: false } });
    await putUrl(a.cookie, "https://example.com/h");
    expect(await (await putUrl(a.cookie, "")).json()).toEqual({ ok: true });
    expect(await data(a.cookie)).toMatchObject({ webhook: { url: null, hasSecret: true } });
    expect((await rotate(a.cookie)).status).toBe(409);
  });

  it("нет ключа шифра на сервере — 503 и секрет не сохраняется без шифра", async () => {
    const a = await make("А");
    delete process.env.PARTNER_SECRET_KEY;
    try {
      expect((await putUrl(a.cookie, "https://example.com/h")).status).toBe(503);
    } finally {
      process.env.PARTNER_SECRET_KEY = SERVER_KEY;
    }
    expect((await data(a.cookie)).webhook).toMatchObject({ hasSecret: false });
  });
});
