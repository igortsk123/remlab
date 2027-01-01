import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import {
  E2E_MANAGER_PREFIX,
  E2E_SEND_PREFIX,
  LK_LINK_CASES,
  LK_MANAGER_CASES,
  SHARED_APARTMENT,
  cleanupLkLinks,
  eventCount,
  linkCase,
  linksOfCompany,
  linksOfManager,
  managerCase,
  seedLkLinks,
  sharedLinks,
} from "../../e2e/fixtures/lk-links";
import { E2E_PARTNER_PREFIX, E2E_PHONE_PREFIX, LK_COMPANIES, cleanupLkRoles, roleCase } from "../../e2e/fixtures/lk-roles";
import { buyerEvent, buyerEventKind, managerStatus, sendStatus } from "@/contracts/send";
import { TOKEN_RE } from "@/lib/token";

// Общая подготовка ссылок покупателей (Z3482, план Астры №141): «Два менеджера, две компании, свои и общие ссылки, несколько событий».
// Первая часть — без базы (состав, id, свои/общие, события по контракту); вторая — на пустой настоящей Postgres (TEST_DATABASE_URL, иначе пропускается):
// строки читает НАСТОЯЩЕЕ хранилище отправок (`PgSendStore`), а не только запросы фикстуры.

const KEY = "o".repeat(40);
const mkEnv = (o: Record<string, string | undefined>): NodeJS.ProcessEnv => o as unknown as NodeJS.ProcessEnv;

describe("lk-links: состав без базы", () => {
  it("менеджеры: в Альфе двое, в Бете один; у каждого свой id с меткой, свой ключ страницы (22 знака, как настоящий), свои контакты", () => {
    expect(LK_MANAGER_CASES.map((m) => [m.company, m.key])).toEqual([["alfa", "alfa-igor"], ["alfa", "alfa-olga"], ["beta", "beta-petr"]]);
    expect(new Set(LK_MANAGER_CASES.map((m) => m.id)).size).toBe(3);
    expect(new Set(LK_MANAGER_CASES.map((m) => m.pageKey)).size).toBe(3);
    expect(new Set(LK_MANAGER_CASES.map((m) => m.publicPhone)).size).toBe(3);
    for (const m of LK_MANAGER_CASES) {
      expect(m.id.startsWith(E2E_MANAGER_PREFIX)).toBe(true);
      expect(m.pageKey).toMatch(TOKEN_RE);
      expect(m.pageKey.startsWith(E2E_SEND_PREFIX)).toBe(true);
      expect(m.publicPhone).toMatch(/^70000\d{6}$/);
      expect(m.publicPhone.startsWith(E2E_PHONE_PREFIX)).toBe(true);
      expect(m.publicTelegram).toMatch(/^e2e_lk_/);
    }
  });

  it("менеджер — это сотрудник кабинета своей компании (привязка по телефону); телефон для покупателей — не телефон сотрудника", () => {
    for (const m of LK_MANAGER_CASES) {
      expect(m.staff.company).toBe(m.company);
      const rc = roleCase(m.staff.company, m.staff.role);
      expect(rc.staffRole).toBe("agent");
      expect(m.publicPhone).not.toBe(rc.phone);
    }
    expect(new Set(LK_MANAGER_CASES.map((m) => roleCase(m.staff.company, m.staff.role).phone)).size).toBe(3);
  });

  it("10 ссылок: у каждой свой id из 22 знаков с меткой; у менеджеров 5 / 3 / 2 своих", () => {
    expect(LK_LINK_CASES).toHaveLength(10);
    expect(new Set(LK_LINK_CASES.map((l) => l.id)).size).toBe(10);
    expect(new Set(LK_LINK_CASES.map((l) => l.key)).size).toBe(10);
    for (const l of LK_LINK_CASES) {
      expect(l.id).toMatch(TOKEN_RE);
      expect(l.id.startsWith(E2E_SEND_PREFIX)).toBe(true);
      expect(l.apartmentId.startsWith(E2E_PARTNER_PREFIX)).toBe(true);
    }
    expect([linksOfManager("alfa-igor"), linksOfManager("alfa-olga"), linksOfManager("beta-petr")].map((x) => x.length)).toEqual([5, 3, 2]);
  });

  it("свои и общие: общая квартира — по ссылке у двух разных менеджеров ОДНОЙ компании; остальные квартиры — у одной ссылки", () => {
    const shared = sharedLinks();
    expect(shared.map((l) => l.manager).sort()).toEqual(["alfa-igor", "alfa-olga"]);
    expect(new Set(shared.map((l) => managerCase(l.manager).company))).toEqual(new Set(["alfa"]));
    expect(shared.every((l) => l.apartmentId === SHARED_APARTMENT)).toBe(true);
    const own = LK_LINK_CASES.filter((l) => l.apartmentId !== SHARED_APARTMENT).map((l) => l.apartmentId);
    expect(new Set(own).size).toBe(own.length);
  });

  it("компании разделены: у Альфы 8 ссылок, у Беты 2; чужих менеджеров и квартир в списке нет", () => {
    expect(linksOfCompany("alfa")).toHaveLength(8);
    expect(linksOfCompany("beta")).toHaveLength(2);
    expect(linksOfCompany("alfa").every((l) => managerCase(l.manager).company === "alfa")).toBe(true);
    expect(linksOfCompany("beta").every((l) => l.manager === "beta-petr" && l.apartmentId !== SHARED_APARTMENT)).toBe(true);
    expect(LK_COMPANIES.alfa.id).not.toBe(LK_COMPANIES.beta.id);
  });

  it("события: 17 штук, у «горячей» ссылки четыре; виды — только из контракта (или «status»), статусы — из контракта", () => {
    expect(LK_LINK_CASES.reduce((n, l) => n + eventCount(l), 0)).toBe(17);
    expect(eventCount(linkCase("a1-engaged"))).toBe(4);
    expect(eventCount(linkCase("a1-sent"))).toBe(0);
    expect(eventCount(linkCase("a2-shared"))).toBe(0);
    const kinds = new Set(LK_LINK_CASES.flatMap((l) => l.events.map((e) => e.kind)));
    for (const k of kinds) expect(k === "status" || buyerEventKind.safeParse(k).success, k).toBe(true);
    expect(kinds).toEqual(new Set(["designer_open", "variant_view", "manager_contact_click", "alternative_request", "flat3d_open", "item_swap", "share", "status"]));
    for (const l of LK_LINK_CASES) {
      expect(sendStatus.safeParse(l.status).success, l.key).toBe(true);
      for (const e of l.events.filter((x) => x.kind !== "status")) expect(buyerEvent.safeParse(e.payload).success, `${l.key}/${e.kind}`).toBe(true);
    }
  });

  it("смены статуса менеджером: от менеджера этой ссылки, на статус, который менеджер вправе ставить, и он же — итог ссылки", () => {
    const changed = LK_LINK_CASES.filter((l) => l.events.some((e) => e.kind === "status"));
    expect(changed.map((l) => l.key).sort()).toEqual(["a2-lost", "b1-deal"]);
    for (const l of changed) {
      const e = l.events.filter((x) => x.kind === "status").at(-1)!;
      expect(managerStatus.safeParse(e.payload.to).success, l.key).toBe(true);
      expect(e.payload.to, l.key).toBe(l.status);
      expect(e.payload.by, l.key).toBe(managerCase(l.manager).id);
      expect(e.payload.from).not.toBe(e.payload.to);
    }
  });

  it("есть и «ссылка без событий», и отозванная, и принесённая из CRM, и сделанная на странице — все пути создания", () => {
    expect(LK_LINK_CASES.some((l) => l.revoked)).toBe(true);
    expect(new Set(LK_LINK_CASES.map((l) => l.createdVia))).toEqual(new Set(["bot", "page", "crm"]));
    expect(LK_LINK_CASES.filter((l) => l.events.length === 0).length).toBeGreaterThanOrEqual(2);
  });

  it("помощники: неизвестное имя — ошибка сразу, а не тихое «ничего»", () => {
    expect(() => linkCase("нет")).toThrow(/нет тестовой ссылки/);
    expect(() => managerCase("beta-igor" as never)).toThrow(/нет тестового менеджера/);
  });
});

const URL = process.env.TEST_DATABASE_URL;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
type Store = InstanceType<typeof import("@/modules/sends/store-pg").PgSendStore>;
let store: Store;
const DBENV = mkEnv({ TEST_DATABASE_URL: URL, TRIAL_OWN_KEY: KEY });

describe.skipIf(!URL)("lk-links: seed и чтение настоящим хранилищем на пустой Postgres", () => {
  const clean = async () => {
    await cleanupLkLinks(pg, DBENV);
    await cleanupLkRoles(pg, DBENV);
  };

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
    store = new (await import("@/modules/sends/store-pg")).PgSendStore();
    await clean();
  }, TRIAL_DB_LOCK_WAIT_MS);

  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("seed: 3 менеджера, 10 ссылок, 17 событий; повторный seed — те же строки, без дублей событий", async () => {
    const a = await seedLkLinks(pg, DBENV);
    expect(a.managers.size).toBe(3);
    expect(a.links.size).toBe(10);
    const count = async () => ({
      m: (await pg`select id from managers where id like ${E2E_MANAGER_PREFIX + "%"}`).length,
      s: (await pg`select id from sends where id like ${E2E_SEND_PREFIX + "%"}`).length,
      e: (await pg`select e.id from send_events e join sends s on s.id = e.send_id where s.id like ${E2E_SEND_PREFIX + "%"}`).length,
    });
    expect(await count()).toEqual({ m: 3, s: 10, e: 17 });
    const b = await seedLkLinks(pg, DBENV);
    expect([...b.managers.values()].map((x) => x.staffId)).toEqual([...a.managers.values()].map((x) => x.staffId));
    expect(await count()).toEqual({ m: 3, s: 10, e: 17 });
  });

  it("менеджер привязан к сотруднику кабинета своей компании по телефону; ключ страницы находит именно его", async () => {
    const s = await seedLkLinks(pg, DBENV);
    for (const m of s.managers.values()) {
      const rc = roleCase(m.staff.company, m.staff.role);
      const [row] = await pg`select partner_id, connect_phone, page_key from managers where id = ${m.id}`;
      expect(row).toMatchObject({ partner_id: LK_COMPANIES[m.company].id, connect_phone: rc.phone, page_key: m.pageKey });
      expect(row!.partner_id).toBe(s.roles.get(m.staff.company, m.staff.role).companyId);
      expect((await store.managerByKey(m.pageKey))?.id).toBe(m.id);
    }
  });

  it("настоящее хранилище: у каждого менеджера — ровно его ссылки, новые сверху; чужих нет", async () => {
    await seedLkLinks(pg, DBENV);
    for (const m of LK_MANAGER_CASES) {
      const got = await store.listSends(m.id, 50);
      const want = linksOfManager(m.key).sort((x, y) => x.minutesAgo - y.minutesAgo).map((l) => l.id);
      expect(got.map((x) => x.id), m.key).toEqual(want);
      expect(new Set(got.map((x) => x.partnerId))).toEqual(new Set([LK_COMPANIES[m.company].id]));
    }
  });

  it("настоящее хранилище: события ссылки — те, что описаны (по числу и по виду); статус и отзыв как описаны", async () => {
    await seedLkLinks(pg, DBENV);
    for (const l of LK_LINK_CASES) {
      const got = await store.getSend(l.id);
      expect(got, l.key).toMatchObject({ status: l.status, revoked: l.revoked, createdVia: l.createdVia, apartmentId: l.apartmentId, managerId: managerCase(l.manager).id });
      const evs = await store.events(l.id, 50);
      expect(evs.map((e) => e.kind).sort(), l.key).toEqual(l.events.map((e) => e.kind).sort());
    }
    const hot = await store.events(linkCase("a1-engaged").id, 50);
    expect(hot.find((e) => e.kind === "alternative_request")?.payload).toMatchObject({ reason: "price" });
    expect(hot.find((e) => e.kind === "manager_contact_click")?.payload).toMatchObject({ purpose: "consult", channel: "telegram" });
  });

  it("свои и общие в базе: общая квартира — две ссылки у двух менеджеров Альфы; администратор Альфы видит 8, Бета — 2, друг друга не видят", async () => {
    await seedLkLinks(pg, DBENV);
    const shared = await pg`select manager_id, partner_id from sends where apartment_id = ${SHARED_APARTMENT} order by manager_id`;
    expect(shared.map((r) => r.manager_id)).toEqual([managerCase("alfa-igor").id, managerCase("alfa-olga").id]);
    expect(new Set(shared.map((r) => r.partner_id))).toEqual(new Set([LK_COMPANIES.alfa.id]));
    expect(await pg`select id from sends where partner_id = ${LK_COMPANIES.alfa.id} and id like ${E2E_SEND_PREFIX + "%"}`).toHaveLength(8);
    expect(await pg`select id from sends where partner_id = ${LK_COMPANIES.beta.id} and id like ${E2E_SEND_PREFIX + "%"}`).toHaveLength(2);
  });

  it("чужой менеджер или ссылка с тем же id у другой компании: seed отказывает и чужую строку не меняет", async () => {
    await clean();
    const foreign = `${E2E_PARTNER_PREFIX}chuzhoj`;
    await pg`insert into partners (id, name, mode) values (${foreign}, 'Чужая', 'test') on conflict (id) do nothing`;
    try {
      const m = managerCase("alfa-igor");
      await pg`insert into managers (id, partner_id, display_name, page_key) values (${m.id}, ${foreign}, 'Чужой менеджер', 'foreign-page-key-0001')`;
      await expect(seedLkLinks(pg, DBENV)).rejects.toThrow(/уже есть у другой компании/);
      expect((await pg`select display_name from managers where id = ${m.id}`)[0]).toMatchObject({ display_name: "Чужой менеджер" });
      await pg`delete from managers where id = ${m.id}`;
      await seedLkLinks(pg, DBENV);
      await pg`update sends set partner_id = ${foreign} where id = ${linkCase("b1-deal").id}`;
      await expect(seedLkLinks(pg, DBENV)).rejects.toThrow(/уже есть у другой компании/);
      expect((await pg`select partner_id from sends where id = ${linkCase("b1-deal").id}`)[0]).toMatchObject({ partner_id: foreign });
    } finally {
      await pg`delete from send_events where send_id in (select id from sends where partner_id = ${foreign})`;
      await pg`delete from sends where partner_id = ${foreign}`;
      await pg`delete from managers where partner_id = ${foreign}`;
      await clean();
      await pg`delete from partners where id = ${foreign}`;
    }
  });

  it("cleanup: убирает только своё (ссылки, события, сигналы, менеджеров); чужие менеджер, ссылка и событие остаются", async () => {
    await clean();
    await seedLkLinks(pg, DBENV);
    const mine = linkCase("a1-engaged").id;
    await pg`insert into signal_outbox (send_id, manager_id, kind, text) values (${mine}, ${managerCase("alfa-igor").id}, 'designer_open', 'тест')`;
    await pg`insert into managers (id, partner_id, display_name, page_key) values ('keep-mgr', 'keep-other-co', 'Другой', 'keep-page-key-000000')`;
    await pg`insert into sends (id, partner_id, apartment_id, manager_id, created_via) values ('keep-send', 'keep-other-co', 'keep-flat', 'keep-mgr', 'bot')`;
    await pg`insert into sends (id, partner_id, apartment_id, manager_id, created_via) values (${E2E_SEND_PREFIX + "chuzhaya-metka___"}, 'keep-other-co', 'keep-flat', 'keep-mgr', 'bot')`;
    await pg`insert into send_events (send_id, kind) values ('keep-send', 'designer_open')`;
    try {
      await cleanupLkLinks(pg, DBENV);
      expect(await pg`select id from sends where id like ${E2E_SEND_PREFIX + "%"} and partner_id like ${E2E_PARTNER_PREFIX + "%"}`).toHaveLength(0);
      expect(await pg`select id from managers where id like ${E2E_MANAGER_PREFIX + "%"}`).toHaveLength(0);
      expect(await pg`select id from send_events where send_id = ${mine}`).toHaveLength(0);
      expect(await pg`select id from signal_outbox where send_id = ${mine}`).toHaveLength(0);
      expect(await pg`select id from managers where id = 'keep-mgr'`).toHaveLength(1);
      expect(await pg`select id from sends where id = 'keep-send'`).toHaveLength(1);
      expect(await pg`select id from send_events where send_id = 'keep-send'`).toHaveLength(1);
      expect(await pg`select id from sends where partner_id = 'keep-other-co'`).toHaveLength(2);   // даже с нашей меткой в id: компания чужая — остаётся
    } finally {
      await pg`delete from send_events where send_id in ('keep-send')`;
      await pg`delete from sends where partner_id = 'keep-other-co'`;
      await pg`delete from managers where id = 'keep-mgr'`;
      await clean();
    }
  });

  it("охранник: боевой режим, нет адреса, чужой адрес — seed и cleanup не ходят в базу", async () => {
    await expect(seedLkLinks(pg, { ...DBENV, NODE_ENV: "production" } as NodeJS.ProcessEnv)).rejects.toThrow(/production/);
    await expect(cleanupLkLinks(pg, mkEnv({ TRIAL_OWN_KEY: KEY }))).rejects.toThrow(/нет TEST_DATABASE_URL/);
    await expect(seedLkLinks(pg, { ...DBENV, TEST_DATABASE_URL: "postgres://u@db.example.com/x" } as NodeJS.ProcessEnv)).rejects.toThrow(/чужом адресе/);
  });
});
