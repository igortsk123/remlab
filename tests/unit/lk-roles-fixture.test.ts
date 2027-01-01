import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { E2E_PARTNER_PREFIX, E2E_PHONE_PREFIX, LK_COMPANIES, LK_ROLE_CASES, assertSafeTestDb, cleanupLkRoles, cookieHeaderFor, lkCookiesFor, roleCase, seedLkRoles } from "../../e2e/fixtures/lk-roles";
import { normalizePhone } from "@/lib/lk/phone";
import { LK_COOKIE, verifyLkSession } from "@/lib/lk/session";

// Общая подготовка тестовых ролей кабинета (Z3052, план Астры №139): «Входы и компании разделены, реальные данные не используются».
// Первая часть — без базы (телефоны, компании, куда ведёт вход, права, охранник базы, cookie); вторая — на пустой настоящей Postgres (TEST_DATABASE_URL, иначе пропускается).

const KEY = "o".repeat(40);
const mkEnv = (o: Record<string, string | undefined>): NodeJS.ProcessEnv => o as unknown as NodeJS.ProcessEnv;
const ENV = mkEnv({ TRIAL_OWN_KEY: KEY });

// Z3844 (доработка Z3052, CHANGES REQUIRED p3 в Z3227): ожидания записаны РУКАМИ, а не берутся из `ROLE_DEFS` фикстуры — иначе тихая смена флагов роли
// (мутант «у agent-try включён API») проходит незамеченной, а от фикстуры зависят спеки 140, 141 и 997. Права считаны по `lib/access/roles.ts`:
// admin — все 15; accountant — 5; агент — 3 своих + 2 за «пробу» (create.try, create.lk) + 2 за API (create.api, docs.view).
const LITERAL = [
  { id: "alfa/admin", staffRole: "admin", canTry: false, canApi: false, home: "/lk/zadaniya", perms: 15, phone: "70000101000" },
  { id: "alfa/accountant", staffRole: "accountant", canTry: false, canApi: false, home: "/lk/limit", perms: 5, phone: "70000102000" },
  { id: "alfa/agent-full", staffRole: "agent", canTry: true, canApi: true, home: "/try", perms: 7, phone: "70000103000" },
  { id: "alfa/agent-try", staffRole: "agent", canTry: true, canApi: false, home: "/try", perms: 5, phone: "70000104000" },
  { id: "alfa/agent-api", staffRole: "agent", canTry: false, canApi: true, home: "/lk/zadaniya", perms: 5, phone: "70000105000" },
  { id: "alfa/agent-none", staffRole: "agent", canTry: false, canApi: false, home: "/lk/zadaniya", perms: 3, phone: "70000106000" },
  { id: "beta/admin", staffRole: "admin", canTry: false, canApi: false, home: "/lk/zadaniya", perms: 15, phone: "70000201000" },
  { id: "beta/accountant", staffRole: "accountant", canTry: false, canApi: false, home: "/lk/limit", perms: 5, phone: "70000202000" },
  { id: "beta/agent-full", staffRole: "agent", canTry: true, canApi: true, home: "/try", perms: 7, phone: "70000203000" },
] as const;
const lit = (id: string) => LITERAL.find((x) => x.id === id)!;

describe("lk-roles: набор ролей без базы", () => {
  it("литеральная таблица 9 случаев (записана руками): id, роль, флаги, куда ведёт вход, число прав, телефон; agent-try — без API", () => {
    expect(LK_ROLE_CASES.map((c) => ({ id: c.id, staffRole: c.staffRole, canTry: c.canTry, canApi: c.canApi, home: c.home, perms: c.perms.length, phone: c.phone }))).toEqual(LITERAL.map((x) => ({ ...x })));
    expect(roleCase("alfa", "agent-try").canApi).toBe(false);          // именно этот флаг сменил мутант p3
    expect(roleCase("alfa", "agent-try").perms).not.toContain("plans.create.api");
    expect(roleCase("alfa", "agent-api").canTry).toBe(false);
  });

  it("9 случаев: 6 в Альфе (все роли и флаги агента), 3 в Бете", () => {
    expect(LK_ROLE_CASES.filter((c) => c.company === "alfa").map((c) => c.role)).toEqual(["admin", "accountant", "agent-full", "agent-try", "agent-api", "agent-none"]);
    expect(LK_ROLE_CASES.filter((c) => c.company === "beta").map((c) => c.role)).toEqual(["admin", "accountant", "agent-full"]);
    expect(LK_ROLE_CASES).toHaveLength(9);
  });

  it("у каждого свой вымышленный телефон: 11 цифр, из диапазона 70000…, кабинет его принимает; повторов нет", () => {
    const phones = LK_ROLE_CASES.map((c) => c.phone);
    expect(new Set(phones).size).toBe(phones.length);
    for (const p of phones) {
      expect(p).toMatch(/^70000\d{6}$/);
      expect(p.startsWith(E2E_PHONE_PREFIX)).toBe(true);
      expect(normalizePhone(p)).toBe(p);
    }
  });

  it("компании разделены: два разных id с меткой, у каждой только свои сотрудники, у Беты нет ролей Альфы сверх нужных", () => {
    const [a, b] = [LK_COMPANIES.alfa, LK_COMPANIES.beta];
    expect(a.id).not.toBe(b.id);
    for (const c of [a, b]) expect(c.id.startsWith(E2E_PARTNER_PREFIX)).toBe(true);
    // номер компании внутри телефона разный — телефон одной компании не может совпасть с телефоном другой
    for (const c of LK_ROLE_CASES) expect(c.phone[5]).toBe(String(LK_COMPANIES[c.company].no));
    expect(LK_ROLE_CASES.filter((c) => c.company === "beta").some((c) => c.role === "agent-none" || c.role === "agent-try" || c.role === "agent-api")).toBe(false);
  });

  it("куда ведёт вход и права — по кабинету (roles.ts), а не придуманные", () => {
    const home = (k: Parameters<typeof roleCase>[1]) => roleCase("alfa", k).home;
    expect(home("admin")).toBe("/lk/zadaniya");
    expect(home("accountant")).toBe("/lk/limit");
    expect(home("agent-full")).toBe("/try");
    expect(home("agent-try")).toBe("/try");
    expect(home("agent-api")).toBe("/lk/zadaniya");
    expect(home("agent-none")).toBe("/lk/zadaniya");
    expect(roleCase("alfa", "admin").perms).toContain("staff.manage");
    expect(roleCase("alfa", "accountant").perms).toContain("finance.view");
    expect(roleCase("alfa", "accountant").perms).not.toContain("plans.create.lk");
    expect(roleCase("alfa", "agent-none").perms).not.toContain("finance.view");
    expect(roleCase("alfa", "agent-none").perms).not.toContain("plans.create.lk");
    expect(roleCase("alfa", "agent-full").perms).toEqual(expect.arrayContaining(["plans.create.lk", "plans.create.api", "docs.view"]));
    expect(roleCase("alfa", "agent-api").perms).not.toContain("plans.create.lk");
    expect(() => roleCase("beta", "agent-none")).toThrow(/нет тестовой роли/);
  });

  it("охранник базы: нет адреса, боевой режим, чужой сервер, нечитаемый адрес — отказ; свой компьютер — можно", () => {
    expect(() => assertSafeTestDb(undefined, {} as NodeJS.ProcessEnv)).toThrow(/нет TEST_DATABASE_URL/);
    expect(() => assertSafeTestDb("postgres://u@127.0.0.1:5432/t", { NODE_ENV: "production" } as NodeJS.ProcessEnv)).toThrow(/production/);
    expect(() => assertSafeTestDb("postgres://u@db.example.com:5432/remlab", {} as NodeJS.ProcessEnv)).toThrow(/чужом адресе/);
    expect(() => assertSafeTestDb("postgres://u@10.0.0.5/remlab", {} as NodeJS.ProcessEnv)).toThrow(/чужом адресе/);
    expect(() => assertSafeTestDb("не адрес", {} as NodeJS.ProcessEnv)).toThrow(/не разобрать/);
    expect(assertSafeTestDb("postgres://remlab@127.0.0.1:55320/t3052", {} as NodeJS.ProcessEnv)).toBe("postgres://remlab@127.0.0.1:55320/t3052");
    expect(assertSafeTestDb("postgres://remlab@localhost/t3052", {} as NodeJS.ProcessEnv)).toContain("localhost");
  });

  it("cookie входа: настоящая подпись кабинета, у разных сотрудников разная, без ключа — ошибка, чужой ключ не подходит", () => {
    const c1 = cookieHeaderFor(11, ENV, 1_000_000_000_000);
    const c2 = cookieHeaderFor(12, ENV, 1_000_000_000_000);
    expect(c1.startsWith(`${LK_COOKIE}=`)).toBe(true);
    expect(c1).not.toBe(c2);
    expect(verifyLkSession(c1.slice(LK_COOKIE.length + 1), 1_000_000_000_500, ENV)?.staffId).toBe(11);
    expect(verifyLkSession(c2.slice(LK_COOKIE.length + 1), 1_000_000_000_500, ENV)?.staffId).toBe(12);
    expect(verifyLkSession(c1.slice(LK_COOKIE.length + 1), 1_000_000_000_500, mkEnv({ TRIAL_OWN_KEY: "x".repeat(40) }))).toBeNull();
    expect(() => cookieHeaderFor(0, ENV)).toThrow(/не получилось подписать/);
    const [pw] = lkCookiesFor("http://127.0.0.1:3100", 11, ENV, 1_000_000_000_000);
    expect(pw).toMatchObject({ name: LK_COOKIE, url: "http://127.0.0.1:3100", httpOnly: true, sameSite: "Lax" });
    expect(`${pw!.name}=${pw!.value}`).toBe(c1);
  });
});

const URL = process.env.TEST_DATABASE_URL;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
type Lib = { auth: typeof import("@/lib/lk/auth") };
let L: Lib;
const DBENV = mkEnv({ TEST_DATABASE_URL: URL, TRIAL_OWN_KEY: KEY });

describe.skipIf(!URL)("lk-roles: seed и вход на пустой настоящей Postgres", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { auth: await import("@/lib/lk/auth") };
    await cleanupLkRoles(pg, DBENV);
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    if (dbLock) await cleanupLkRoles(pg, DBENV);
    await pg?.end();
    await dbLock?.release();
  });

  const asPartner = (cookie: string) => L.auth.partnerOfRequest(new Request("https://x.test/api/lk/limit", { headers: { cookie } }), Date.now(), true);

  it("seed: 2 компании и 9 сотрудников, роли и флаги как описаны; второй seed — те же строки, не дубли", async () => {
    const a = await seedLkRoles(pg, DBENV);
    expect(a.byId.size).toBe(9);
    const staff = await pg`select partner_id, phone, role, can_try, can_api, active from partner_staff where partner_id like ${E2E_PARTNER_PREFIX + "%"} order by phone`;
    expect(staff).toHaveLength(9);
    expect(await pg`select id from partners where id like ${E2E_PARTNER_PREFIX + "%"}`).toHaveLength(2);
    for (const x of LITERAL) {        // ожидания из литеральной таблицы, не из фикстуры (Z3844)
      expect(staff.find((r) => r.phone === x.phone), x.id).toMatchObject({ partner_id: LK_COMPANIES[x.id.startsWith("alfa") ? "alfa" : "beta"].id, role: x.staffRole, can_try: x.canTry, can_api: x.canApi, active: true });
    }
    const b = await seedLkRoles(pg, DBENV);
    expect([...b.byId.values()].map((x) => x.staffId)).toEqual([...a.byId.values()].map((x) => x.staffId));
    expect(await pg`select id from partner_staff where partner_id like ${E2E_PARTNER_PREFIX + "%"}`).toHaveLength(9);
  });

  it("вход: cookie каждой роли открывает именно её сотрудника и её компанию; Альфа и Бета не смешиваются", async () => {
    const s = await seedLkRoles(pg, DBENV);
    for (const r of s.byId.values()) {
      const me = await asPartner(r.cookie);
      const x = lit(r.id);            // что должно быть — из литеральной таблицы (Z3844)
      expect(me, r.id).toMatchObject({ id: r.companyId, staffId: r.staffId, staffRole: x.staffRole, canTry: x.canTry && x.staffRole === "agent", canApi: x.canApi && x.staffRole === "agent" });
    }
    const alfa = await asPartner(s.get("alfa", "admin").cookie);
    const beta = await asPartner(s.get("beta", "admin").cookie);
    expect(alfa!.id).not.toBe(beta!.id);
    expect(alfa!.staffId).not.toBe(beta!.staffId);
    expect(await asPartner("lk_partner=1.9999999999999.abc")).toBeNull();
  });

  it("чужой телефон: номер занят не тестовой компанией — seed отказывает и чужого сотрудника не меняет", async () => {
    await cleanupLkRoles(pg, DBENV);
    const foreign = `${E2E_PARTNER_PREFIX}chuzhoj`;
    await pg`insert into partners (id, name, mode) values (${foreign}, 'Чужая', 'test')`;
    try {
      await pg`insert into partner_staff (partner_id, phone, role, name) values (${foreign}, ${roleCase("alfa", "admin").phone}, 'accountant', 'Чужой')`;
      await expect(seedLkRoles(pg, DBENV)).rejects.toThrow(/уже занят/);
      expect((await pg`select role, name from partner_staff where phone = ${roleCase("alfa", "admin").phone}`)[0]).toMatchObject({ role: "accountant", name: "Чужой" });
    } finally {
      await pg`delete from partner_staff where partner_id = ${foreign}`;
      await pg`delete from partners where id = ${foreign}`;
    }
  });

  it("cleanup: убирает только своё; чужая компания и её сотрудник остаются", async () => {
    await cleanupLkRoles(pg, DBENV);
    await seedLkRoles(pg, DBENV);
    await pg`insert into partners (id, name, mode) values ('keep-other-co', 'Другая', 'test') on conflict (id) do nothing`;
    await pg`insert into partner_staff (partner_id, phone, role, name) values ('keep-other-co', '79001230000', 'admin', 'Другой') on conflict do nothing`;
    try {
      await cleanupLkRoles(pg, DBENV);
      expect(await pg`select id from partner_staff where partner_id like ${E2E_PARTNER_PREFIX + "%"}`).toHaveLength(0);
      expect(await pg`select id from partners where id like ${E2E_PARTNER_PREFIX + "%"}`).toHaveLength(0);
      expect(await pg`select id from partner_staff where partner_id = 'keep-other-co'`).toHaveLength(1);
    } finally {
      await pg`delete from partner_staff where partner_id = 'keep-other-co'`;
      await pg`delete from partners where id = 'keep-other-co'`;
    }
  });

  it("cleanup не трогает сотрудника с чужим телефоном даже внутри тестовой компании (вместе с ним остаётся и компания), потом убирает всё (Z3844)", async () => {
    await cleanupLkRoles(pg, DBENV);
    await seedLkRoles(pg, DBENV);
    const alfa = LK_COMPANIES.alfa.id;
    const chuzhoj = "79005550000";                                    // не из вымышленного диапазона 70000…
    await pg`insert into partner_staff (partner_id, phone, role, name) values (${alfa}, ${chuzhoj}, 'agent', 'Посторонний') on conflict do nothing`;
    try {
      await cleanupLkRoles(pg, DBENV);
      expect(await pg`select id from partner_staff where phone = ${chuzhoj}`, "чужой телефон удалён").toHaveLength(1);
      expect(await pg`select id from partner_staff where phone like ${E2E_PHONE_PREFIX + "%"}`, "свои не убраны").toHaveLength(0);
      expect(await pg`select id from partners where id = ${alfa}`, "компания с чужим сотрудником удалена").toHaveLength(1);
      expect(await pg`select id from partners where id = ${LK_COMPANIES.beta.id}`, "пустая Бета не убрана").toHaveLength(0);
    } finally {
      await pg`delete from partner_staff where phone = ${chuzhoj}`;
      await cleanupLkRoles(pg, DBENV);
    }
    expect(await pg`select id from partners where id like ${E2E_PARTNER_PREFIX + "%"}`).toHaveLength(0);
  });

  it("охранник: боевой режим и чужой адрес — seed и cleanup не ходят в базу", async () => {
    await expect(seedLkRoles(pg, { ...DBENV, NODE_ENV: "production" } as NodeJS.ProcessEnv)).rejects.toThrow(/production/);
    await expect(cleanupLkRoles(pg, mkEnv({ TRIAL_OWN_KEY: KEY }))).rejects.toThrow(/нет TEST_DATABASE_URL/);
    await expect(seedLkRoles(pg, { ...DBENV, TEST_DATABASE_URL: "postgres://u@db.example.com/x" } as NodeJS.ProcessEnv)).rejects.toThrow(/чужом адресе/);
  });
});
