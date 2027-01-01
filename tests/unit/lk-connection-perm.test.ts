import { promises as fs } from "node:fs";
import path from "node:path";
import { randomBytes } from "node:crypto";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { STAFF_ROLES, can, type StaffRole } from "@/lib/access/roles";

// Права «Подключения» — ключи сайта (Z4229, план Астры №054): список ключей и выпуск нового — ТОЛЬКО у того, у кого есть право `keys.company` (сейчас — администратор компании).
// На НАСТОЯЩЕЙ Postgres (только при TEST_DATABASE_URL, база — пустая и своя). Что проверяем:
//  • каждой роли — ровно то, что говорит таблица прав (`can(…, "keys.company")`) и то, что записано словами ниже (админ — да; бухгалтер и агент — нет, даже агент с правом API);
//  • список: у кого права нет — 403 `forbidden_perm`; выпуск: 403 `forbidden_role` (ответ, который ждёт экран); у отказанного в базе ничего не появилось;
//  • отказ — ДО разбора тела: кривое название у чужого — тот же 401/403, не 400 `bad_label`; у администратора — 400 и ничего не создано;
//  • личный ключ агента выпускает только администратор; бухгалтеру и самому агенту — 403, даже с верным номером агента;
//  • нет входа — 401; чужой Origin — 403 `forbidden`; остановленная компания: выпуск — 403 `company_stopped`, список — читается.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const SERVER_KEY = randomBytes(32).toString("base64");
const P = "lkcp-";
/** Что сегодня умеет каждая роль с ключами компании — выписано руками, не выводом кода. */
const KEYS_EXPECTED: Record<StaffRole, boolean> = { admin: true, accountant: false, agent: false };

type Lib = { keys: typeof import("@/app/api/lk/keys/route"); lk: typeof import("@/lib/lk/session") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `192.0.2.${1 + Math.floor(Math.random() * 250)}`;
const hdr = (cookie: string | null, extra: Record<string, string> = {}) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra });
const list = (cookie: string | null, extra: Record<string, string> = {}) => L.keys.GET(new Request("https://x.test/api/lk/keys", { headers: { ...(cookie ? { cookie } : {}), ...extra } }));
const create = (cookie: string | null, body?: unknown, extra: Record<string, string> = {}) =>
  L.keys.POST(new Request("https://x.test/api/lk/keys", { method: "POST", headers: hdr(cookie, extra), body: typeof body === "string" ? body : JSON.stringify(body ?? {}) }));

type Made = { id: string; staffId: number; cookie: string };
/** Компания и один сотрудник нужной роли; `api` — у агента право API (его личный ключ выпускает администратор). */
async function make(role: StaffRole, opts: { stopped?: boolean; api?: boolean; partner?: string } = {}): Promise<Made> {
  const id = opts.partner ?? `${P}${Date.now().toString(36)}${++n}`;
  if (!opts.partner) await pg`insert into partners (id, name, mode, email, stopped) values (${id}, ${"Права подключения Z4229 " + id}, 'test', ${`${id}@z4229.example`}, ${opts.stopped ?? false})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role, can_api) values (${id}, ${`${role}${++n}@${id}.z4229.example`}, ${role}, ${opts.api ?? false}) returning id`;
  return { id, staffId: Number(s!.id), cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}
const keyCount = async (id: string) => Number((await pg`select count(*)::int as n from partner_keys where partner_id = ${id}`)[0]!.n);

describe.skipIf(!URL)("права подключения: ключи сайта (Z4229, real postgres)", () => {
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
    L = { keys: await import("@/app/api/lk/keys/route"), lk: await import("@/lib/lk/session") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    delete process.env.PARTNER_SECRET_KEY;
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("таблица прав на ключи: у администратора есть, у бухгалтера и агента (в том числе с API и с /try) — нет", () => {
    for (const role of STAFF_ROLES) {
      expect(can({ role, staffId: 1, canTry: false, canApi: false }, "keys.company"), role).toBe(KEYS_EXPECTED[role]);
      expect(can({ role, staffId: 1, canTry: true, canApi: true }, "keys.company"), `${role} с флагами`).toBe(KEYS_EXPECTED[role]);
    }
  });

  for (const role of STAFF_ROLES) {
    it(`роль «${role}»: ${KEYS_EXPECTED[role] ? "видит список и выпускает ключ" : "не видит список и не выпускает ключ"} — как в таблице прав (keys.company)`, async () => {
      const c = await make(role);
      const seen = await list(c.cookie);
      const made = await create(c.cookie, { label: "сайт" });
      if (KEYS_EXPECTED[role]) {
        expect(seen.status).toBe(200);
        expect(((await seen.json()) as { keys: unknown[] }).keys).toEqual([]);
        expect(made.status).toBe(200);
        const b = (await made.json()) as { ok: boolean; key: string };
        expect(b.ok).toBe(true);
        expect(b.key).toMatch(/^rl_/);
        expect(await keyCount(c.id)).toBe(1);
        const after = JSON.stringify(await (await list(c.cookie)).json());
        expect(after).not.toContain(b.key);   // сам ключ — один раз, в списке его нет
      } else {
        expect(seen.status).toBe(403);
        expect(await seen.json()).toEqual({ error: "forbidden_perm" });
        expect(made.status).toBe(403);
        expect(await made.json()).toEqual({ error: "forbidden_role" });
        expect(await keyCount(c.id)).toBe(0);
      }
    });
  }

  it("агент с правом API и /try — всё равно не видит ключи компании и не выпускает их", async () => {
    const a = await make("agent", { api: true });
    await pg`update partner_staff set can_try = true where id = ${a.staffId}`;
    expect((await list(a.cookie)).status).toBe(403);
    const res = await create(a.cookie, { label: "мой" });
    expect([res.status, await res.json()]).toEqual([403, { error: "forbidden_role" }]);
    expect(await keyCount(a.id)).toBe(0);
  });

  it("кривое название у того, кому нельзя: отказ по праву (403) или входу (401), а не «плохое название» (400); у администратора — 400 и ничего не создано", async () => {
    const adm = await make("admin");
    const acc = await make("accountant", { partner: adm.id });
    const agent = await make("agent", { partner: adm.id });
    const bad: unknown[] = ["x".repeat(200), "a<b>", "строка\u0001с управляющим знаком", 123, ["a"], { a: 1 }];
    for (const label of bad) {
      for (const who of [acc, agent]) {
        const res = await create(who.cookie, { label });
        expect([label, res.status, await res.json()]).toEqual([label, 403, { error: "forbidden_role" }]);
      }
      const none = await create(null, { label });
      expect([label, none.status, await none.json()]).toEqual([label, 401, { error: "unauthorized" }]);
      const ok = await create(adm.cookie, { label });
      expect([label, ok.status, await ok.json()]).toEqual([label, 400, { error: "bad_label" }]);
    }
    expect(await keyCount(adm.id)).toBe(0);
  });

  it("кривое тело (не JSON, не объект) у чужого — тот же отказ по праву; у администратора — ключ с названием по умолчанию", async () => {
    const adm = await make("admin");
    const acc = await make("accountant", { partner: adm.id });
    for (const raw of ["не json", "[1,2]", "null"]) {
      expect([raw, (await create(acc.cookie, raw)).status]).toEqual([raw, 403]);
      expect([raw, (await create(null, raw)).status]).toEqual([raw, 401]);
    }
    expect(await keyCount(adm.id)).toBe(0);
    expect((await create(adm.cookie, "не json")).status).toBe(200);
    expect(await keyCount(adm.id)).toBe(1);
  });

  it("личный ключ агента выпускает только администратор: бухгалтеру и самому агенту — 403 даже с верным номером агента; администратору — 200, ключ привязан к агенту", async () => {
    const adm = await make("admin");
    const acc = await make("accountant", { partner: adm.id });
    const agent = await make("agent", { partner: adm.id, api: true });
    for (const who of [acc, agent]) {
      const res = await create(who.cookie, { label: "личный", staffId: agent.staffId });
      expect([res.status, await res.json()]).toEqual([403, { error: "forbidden_role" }]);
    }
    expect(await keyCount(adm.id)).toBe(0);
    const ok = await create(adm.cookie, { label: "личный", staffId: agent.staffId });
    expect(ok.status).toBe(200);
    const [k] = await pg`select staff_id from partner_keys where partner_id = ${adm.id}`;
    expect(Number(k!.staff_id)).toBe(agent.staffId);
    const noApi = await make("agent", { partner: adm.id, api: false });
    const bad = await create(adm.cookie, { label: "личный", staffId: noApi.staffId });
    expect([bad.status, await bad.json()]).toEqual([400, { error: "bad_staff" }]);   // администратору — ответ по существу, не отказ по праву
    expect(await keyCount(adm.id)).toBe(1);
  });

  it("личный ключ администратора — только настоящему агенту своей компании: агент другой компании, выключенный агент, бухгалтер с правом API, несуществующий и кривой номер — 400 bad_staff, ключей 0 (возврат p23: C13–C15)", async () => {
    const adm = await make("admin");
    const foreign = await make("agent", { api: true });                                   // агент с правом API, но ДРУГОЙ компании
    const off = await make("agent", { partner: adm.id, api: true });
    await pg`update partner_staff set active = false where id = ${off.staffId}`;          // выключенный сотрудник
    const acc = await make("accountant", { partner: adm.id, api: true });                 // не агент, право API у него отмечено
    const good = await make("agent", { partner: adm.id, api: true });
    const badIds: Array<[string, unknown]> = [["агент другой компании", foreign.staffId], ["выключенный агент", off.staffId], ["бухгалтер с правом API", acc.staffId],
      ["несуществующий", 999999999], ["ноль", 0], ["отрицательный", -1], ["дробный", 1.5], ["строка", "abc"]];
    for (const [name, staffId] of badIds) {
      const res = await create(adm.cookie, { label: "личный", staffId });
      expect([name, res.status, await res.json()]).toEqual([name, 400, { error: "bad_staff" }]);
    }
    expect(await keyCount(adm.id)).toBe(0);
    expect(await keyCount(foreign.id)).toBe(0);                                           // и у чужой компании ключ не появился
    const ok = await create(adm.cookie, { label: "личный", staffId: good.staffId });       // контроль: настоящему агенту — выпускается
    expect(ok.status).toBe(200);
    expect(await keyCount(adm.id)).toBe(1);
    const [k] = await pg`select staff_id from partner_keys where partner_id = ${adm.id}`;
    expect(Number(k!.staff_id)).toBe(good.staffId);
  });

  it("без входа — 401 на список и выпуск, в том числе с битой сессией; ничего не создаётся", async () => {
    const c = await make("admin");
    expect((await list(null)).status).toBe(401);
    expect((await list(`${L.lk.LK_COOKIE}=garbage`)).status).toBe(401);
    for (const res of [await create(null, { label: "x" }), await create(`${L.lk.LK_COOKIE}=garbage`, { label: "x" })]) {
      expect(res.status).toBe(401);
      expect(await res.json()).toEqual({ error: "unauthorized" });
    }
    expect(await keyCount(c.id)).toBe(0);
  });

  it("чужой Origin — 403 даже у администратора и даже с кривым названием; ключ не создан", async () => {
    const c = await make("admin");
    const evil = { origin: "https://evil.example" };
    for (const body of [{ label: "x" }, { label: "x".repeat(200) }]) {
      const res = await create(c.cookie, body, evil);
      expect([res.status, await res.json()]).toEqual([403, { error: "forbidden" }]);
    }
    expect(await keyCount(c.id)).toBe(0);
  });

  it("остановленная компания: выпуск даже администратору — 403 company_stopped (и с кривым названием), ключ не создан; список читается", async () => {
    const c = await make("admin", { stopped: true });
    for (const body of [{ label: "x" }, { label: "x".repeat(200) }]) {
      const res = await create(c.cookie, body);
      expect([res.status, await res.json()]).toEqual([403, { error: "company_stopped" }]);
    }
    expect(await keyCount(c.id)).toBe(0);
    const seen = await list(c.cookie);
    expect(seen.status).toBe(200);
    expect(((await seen.json()) as { keys: unknown[] }).keys).toEqual([]);
  });
});
