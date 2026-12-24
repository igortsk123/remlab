import { promises as fs } from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Вход партнёра в кабинет на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, кадр 1): ключ доступа → cookie → «кто вошёл».
// Один ответ на любую неудачу (ни «нет такого», ни «отозван»), чужой Origin — 403, перебор — 429, остановленный партнёр не входит и сразу вылетает.
// Гоняется только при TEST_DATABASE_URL (CI — job с сервисом postgres), иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lklg-";

type Lib = {
  login: typeof import("@/app/api/lk/login/route");
  session: typeof import("@/app/api/lk/session/route");
  lk: typeof import("@/lib/lk/session");
  admin: typeof import("@/lib/admin/session");
  keys: typeof import("@/lib/partner-api/keys");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

// у каждого прогона свой «адрес», иначе счётчики попыток (они в базе) мешают повторам
const ip = () => `198.51.100.${1 + Math.floor(Math.random() * 250)}`;
const post = (body: unknown, extra: Record<string, string> = {}) =>
  L.login.POST(new Request("https://x.test/api/lk/login", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip(), ...extra }, body: typeof body === "string" ? body : JSON.stringify(body) }));
const whoami = (cookie: string | null) => L.session.GET(new Request("https://x.test/api/lk/session", { headers: cookie ? { cookie } : {} }));
const cookieOf = (r: Response): string | null => {
  const sc = r.headers.get("set-cookie");
  return sc ? sc.split(";")[0]! : null;
};

async function partner(id: string, name: string, o: { stopped?: boolean; scopes?: string[]; active?: boolean } = {}) {
  await pg`insert into partners (id, name, mode, stopped) values (${id}, ${name}, 'live', ${o.stopped ?? false})`;
  const k = L.keys.newApiKey("live", (n) => randomBytes(n));
  await pg`insert into partner_keys (key_hash, partner_id, scopes, active) values (${k.hash}, ${id}, ${o.scopes ?? ["api"]}, ${o.active ?? true})`;
  return k.key;
}

describe.skipIf(!URL)("кабинет партнёра: вход по ключу (real postgres)", () => {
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
      for (const f of (await fs.readdir(initDir)).filter((n) => /^\d{3}-.*\.sql$/.test(n) && !n.startsWith("002-")).sort()) {
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      }
    });
    L = {
      login: await import("@/app/api/lk/login/route"),
      session: await import("@/app/api/lk/session/route"),
      lk: await import("@/lib/lk/session"),
      admin: await import("@/lib/admin/session"),
      keys: await import("@/lib/partner-api/keys"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("верный ключ: 200, cookie, партнёр виден по cookie; ключа и почты в ответах нет", async () => {
    const key = await partner(P + "a", "Сайт «Квартиры 24»");
    const r = await post({ key: ` ${key} ` });   // пробелы по краям при вставке — не беда
    expect(r.status).toBe(200);
    const txt = await r.text();
    expect(txt).not.toContain(key);
    expect(JSON.parse(txt)).toEqual({ ok: true, next: "/lk/limit" });
    const sc = r.headers.get("set-cookie")!;
    expect(sc).toMatch(/HttpOnly/);
    expect(sc).toMatch(/SameSite=Lax/);
    expect(sc).not.toContain(key);
    const cookie = cookieOf(r)!;
    expect(L.lk.verifyLkToken(cookie.split("=")[1], Date.now())).toBe(P + "a");
    const me = await whoami(cookie);
    expect(me.status).toBe(200);
    expect(await me.json()).toEqual({ partner: { id: P + "a", name: "Сайт «Квартиры 24»" } });
  });

  it("любая неудача — один и тот же ответ 401 bad_key: не тот ключ, мусор, пусто, ключ отчёта, отозванный", async () => {
    const wrongButValid = L.keys.newApiKey("live", (n) => randomBytes(n)).key;
    const report = await partner(P + "r", "Отчётный", { scopes: ["report"] });
    const revoked = await partner(P + "x", "Отозванный", { active: false });
    const bodies: unknown[] = [{ key: wrongButValid }, { key: "rl_live_коротко" }, { key: "" }, { key: 42 }, { key: "x".repeat(500) }, {}, "не json", { key: report }, { key: revoked }];
    for (const b of bodies) {
      const r = await post(b);
      expect(r.status).toBe(401);
      expect(r.headers.get("set-cookie")).toBeNull();
      expect(await r.json()).toEqual({ error: "bad_key" });
    }
  });

  it("остановленный партнёр не входит; уже вошедшего кабинет закрывает сразу (по базе, не по сроку cookie)", async () => {
    const key = await partner(P + "s", "Скоро остановят");
    const ok = await post({ key });
    const cookie = cookieOf(ok)!;
    expect((await whoami(cookie)).status).toBe(200);
    await pg`update partners set stopped = true where id = ${P + "s"}`;
    expect((await whoami(cookie)).status).toBe(401);
    expect((await post({ key })).status).toBe(401);
    await pg`update partners set stopped = false where id = ${P + "s"}`;
    await pg`delete from partner_keys where partner_id = ${P + "s"}`;
    await pg`delete from partners where id = ${P + "s"}`;
    expect((await whoami(cookie)).status).toBe(401);   // партнёр удалён
  });

  it("каждый видит только себя; cookie без подписи, чужая подпись и cookie владельца — 401", async () => {
    const a = await partner(P + "a", "Первый");
    const b = await partner(P + "b", "Второй");
    const ca = cookieOf(await post({ key: a }))!;
    const cb = cookieOf(await post({ key: b }))!;
    expect(((await (await whoami(ca)).json()) as { partner: { name: string } }).partner.name).toBe("Первый");
    expect(((await (await whoami(cb)).json()) as { partner: { name: string } }).partner.name).toBe("Второй");
    // подмена партнёра в своей cookie
    const [, rest] = ca.split("=") as [string, string];
    const [, until, mac] = rest.split(".") as [string, string, string];
    expect((await whoami(`${L.lk.LK_COOKIE}=${P}b.${until}.${mac}`)).status).toBe(401);
    expect((await whoami(null)).status).toBe(401);
    expect((await whoami(`${L.lk.LK_COOKIE}=garbage`)).status).toBe(401);
    expect((await whoami(`${L.admin.ADMIN_COOKIE}=${L.admin.signAdminToken(Date.now())!}`)).status).toBe(401);
  });

  it("чужой Origin — 403 и без cookie, даже с верным ключом", async () => {
    const key = await partner(P + "o", "Origin");
    const r = await post({ key }, { origin: "https://evil.example" });
    expect(r.status).toBe(403);
    expect(r.headers.get("set-cookie")).toBeNull();
    expect((await post({ key }, { origin: "https://x.test" })).status).toBe(200);   // свой хост — можно
  });

  it("перебор: с одного адреса 10 попыток за 10 минут, одиннадцатая — 429 с Retry-After, и верный ключ тоже ждёт", async () => {
    const key = await partner(P + "l", "Лимит");
    const addr = ip();
    const bad = L.keys.newApiKey("live", (n) => randomBytes(n)).key;
    const go = (k: string) => L.login.POST(new Request("https://x.test/api/lk/login", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": addr }, body: JSON.stringify({ key: k }) }));
    for (let i = 0; i < 10; i++) expect((await go(bad)).status).toBe(401);
    const r = await go(key);
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);
    expect(r.headers.get("set-cookie")).toBeNull();
  });
});
