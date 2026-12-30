import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { haveJobCols } from "./_usage-cols";

// Z149 шаг 4: отчёт владельца «Ссылки покупателей» (GET /api/usage/admin) на НАСТОЯЩЕЙ Postgres (TEST_DATABASE_URL — только пустая база): доступ, воронка, таблица и потолок строк,
// ОДИН фильтр «тестовых» на все блоки (задания, визиты, устройства, дневная сводка), карточка ссылки. Настоящих распознаваний нет.

const URL = process.env.TEST_DATABASE_URL;
const P = "usga-";
const A = P + "a", B = P + "b", T = P + "t";
const NOW = new Date();
const OWN = "o".repeat(40);
const OWNER_PHONE = "79001112233", STAFF_PHONE = "79004445566";

let pg: postgresT.Sql;
let dbLock: TrialDbLock | undefined;
let emit: typeof import("@/lib/usage/emit");
let route: typeof import("@/app/api/usage/admin/route");
let session: typeof import("@/lib/admin/session");
let n = 0;
let HAVE = false;
const st: Record<string, number> = {};

describe.skipIf(!URL)("использование: отчёт владельца «Ссылки покупателей» (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.USAGE_TZ = "Europe/London";
    process.env.ADMIN_PHONES = `${OWNER_PHONE},${STAFF_PHONE}`;     // настоящая роль: владелец — из ADMIN_OWNER_PHONES, второй администратор — сотрудник
    process.env.ADMIN_OWNER_PHONES = OWNER_PHONE;
    delete (globalThis as { __remlabUsage?: unknown }).__remlabUsage;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    HAVE = await haveJobCols(pg);
    emit = await import("@/lib/usage/emit"); route = await import("@/app/api/usage/admin/route"); session = await import("@/lib/admin/session");
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    // Z177-q72: сводка по дням (dayFacts) суммирует ВСЕ партнёры, в том числе пустой partner_id от других *-db файлов (usage-db) — на пустой базе их нет
    await pg`delete from usage_daily where partner_id = '' and day >= current_date - 16`;
    await pg`delete from usage_events where job_id like ${P + "%"} or partner_id like ${P + "%"}`;
    await pg`delete from usage_daily where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  afterAll(async () => {
    delete process.env.ADMIN_PHONES;
    delete process.env.ADMIN_OWNER_PHONES;
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const ix = (name: string, fn: () => Promise<void>) => it(name, async (c) => { if (!HAVE) return c.skip(); await fn(); });

  const staff = async (partner: string, email: string) => Number((await pg`insert into partner_staff (partner_id, email, role) values (${partner}, ${email}, 'admin') returning id`)[0]!.id);
  const job = async (jid: string, partner: string, who: number, status: string, o: { test?: boolean; createdAt?: Date } = {}) => {
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, created_by_staff_id, source_channel, is_test, result_expires_at, finished_at, created_at)
      values (${jid}, ${status}, 'image/jpeg', 1, ${partner}, ${who}, 'lk', ${!!o.test}, now() + interval '10 days', ${status === "done" ? new Date() : null}, ${o.createdAt ?? new Date()})`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partner}, 'reserve', -1, ${jid})`;
  };
  const pub = (jid: string) => emit.usageEvent("tour.published", { jobId: jid, detail: { by: "ready" }, at: NOW });
  const open = (jid: string, sid: string, device: "mobile" | "tablet" | "desktop") => emit.usageEvent("buyer.open", { jobId: jid, sid, device, channel: "buyer", at: NOW });
  const adminCookie = () => `${session.ADMIN_COOKIE}=${session.signAdminToken(Date.now())!}`;
  const phoneCookie = (phone: string) => `${session.ADMIN_COOKIE}=${session.signAdminToken(Date.now(), process.env, phone)!}`;
  const ownerCookie = () => phoneCookie(OWNER_PHONE), staffCookie = () => phoneCookie(STAFF_PHONE);
  const get = (qs = "", cookie: string | null = adminCookie()) =>
    route.GET(new Request(`https://x.test/api/usage/admin${qs}`, { headers: { "x-forwarded-for": `10.8.${++n % 250}.${(n >> 8) % 250}`, ...(cookie ? { cookie } : {}) } }));
  const json = async (qs = "") => JSON.parse(await (await get(qs)).text());
  const mine = (j: { table: { id: string }[] }) => j.table.map((x) => x.id).filter((x) => x.startsWith(P)).sort();

  beforeEach(async () => {
    if (!HAVE) return;
    await clean();
    for (const [id, mode] of [[A, "live"], [B, "live"], [T, "test"]] as const) await pg`insert into partners (id, name, mode) values (${id}, ${id + " имя"}, ${mode})`;
    st.a1 = await staff(A, "ivan@a.example"); st.a2 = await staff(A, "petr@a.example"); st.b1 = await staff(B, "b@b.example"); st.t1 = await staff(T, "t@t.example");
    await job(P + "ja1", A, st.a1!, "done"); await job(P + "ja2", A, st.a2!, "done"); await job(P + "ja3", A, st.a1!, "failed"); await job(P + "ja4", A, st.a1!, "done", { test: true });
    await job(P + "jb1", B, st.b1!, "done"); await job(P + "jt1", T, st.t1!, "done");
    for (const j of ["ja1", "ja2", "ja4", "jb1", "jt1"]) await pub(P + j);
    // ja1: два визита; первый смотрел комнату, менял мебель, ушёл в магазин; ссылку копировали
    await open(P + "ja1", "sid-aaa-1111", "mobile"); await open(P + "ja1", "sid-aaa-2222", "desktop");
    await emit.usageEvent("buyer.room_view", { jobId: P + "ja1", sid: "sid-aaa-1111", roomKey: "kitchen", channel: "buyer", at: NOW });
    await emit.usageEvent("product.replace", { jobId: P + "ja1", sid: "sid-aaa-1111", itemId: "sku-new", detail: { from: "sku-old" }, channel: "buyer", at: NOW });
    await emit.usageEvent("shop.click", { jobId: P + "ja1", sid: "sid-aaa-1111", itemId: "sku-new", detail: { host: "shop.example" }, channel: "buyer", at: NOW });
    await emit.usageEvent("buyer.pulse", { jobId: P + "ja1", sid: "sid-aaa-1111", detail: { activeSec: 90 }, channel: "buyer", at: NOW });
    await emit.usageEvent("tour.link_copied", { jobId: P + "ja1", staffId: st.a1!, at: NOW });
    await open(P + "jb1", "sid-bbb-1111", "tablet");
    await open(P + "jt1", "sid-ttt-1111", "mobile");   // компания в режиме «тест»: задание не помечено, но компания — тестовая
    await open(P + "ja4", "sid-aa4-1111", "mobile");   // задание помечено «тест»
  });

  ix("нет входа и чужая cookie — 404; владелец — 200 без кэша; параметры проверяются", async () => {
    expect((await get("", null)).status).toBe(404);
    expect((await get("", `${session.ADMIN_COOKIE}=bad`)).status).toBe(404);
    const ok = await get();
    expect(ok.status).toBe(200);
    expect(ok.headers.get("cache-control")).toBe("no-store");
    for (const [qs, code] of [["?partner=a%20b", "bad_partner"], ["?agent=x", "bad_agent"], ["?test=2", "bad_test"], ["?job=a%2Fb", "bad_job"], ["?limit=9999", "bad_limit"]] as const) {
      const r = await get(qs);
      expect(r.status).toBe(400);
      expect(await r.json()).toEqual({ error: code });
    }
  });

  ix("по умолчанию без тестовых (и помеченных, и компаний в режиме «тест»): ссылки, воронка, визиты, устройства, дневная сводка — все с ОДНИМ фильтром", async () => {
    const j = await json();
    expect(mine(j)).toEqual([P + "ja1", P + "ja2", P + "jb1"]);
    expect(j.summary).toMatchObject({ links: expect.any(Number) });
    expect(j.funnel.map((s: { n: number }) => s.n).slice(0, 5)).toEqual([3, 2, 1, 1, 1]);
    expect(j.devices).toMatchObject({ mobile: 1, desktop: 1, tablet: 1 });
    expect(j.summary.visits).toBe(3);
    expect(j.summary.medianActiveSec).toBe(90);
    expect(j.days).toHaveLength(14);
    expect(j.days.reduce((a: number, d: { visits: number }) => a + d.visits, 0)).toBe(3);
    expect(j.test).toBe(false);
  });

  ix("test=1: считаем и тестовые — везде сразу (ссылки, визиты, устройства, дни); тестовые помечены в таблице", async () => {
    const j = await json("?test=1");
    expect(mine(j)).toEqual([P + "ja1", P + "ja2", P + "ja4", P + "jb1", P + "jt1"]);
    expect(j.funnel[0].n).toBe(5);
    expect(j.devices.mobile).toBe(3);
    expect(j.summary.visits).toBe(5);
    expect(j.days.reduce((a: number, d: { visits: number }) => a + d.visits, 0)).toBe(5);
    const flags = Object.fromEntries(j.table.filter((x: { id: string }) => x.id.startsWith(P)).map((x: { id: string; test: boolean }) => [x.id, x.test]));
    expect(flags).toEqual({ [P + "ja1"]: false, [P + "ja2"]: false, [P + "ja4"]: true, [P + "jb1"]: false, [P + "jt1"]: true });
  });

  ix("воронка и таблица: ступени, строка ссылки, не готовые задания в таблицу не входят", async () => {
    const j = await json(`?partner=${A}`);
    expect(mine(j)).toEqual([P + "ja1", P + "ja2"]);
    expect(j.funnel.map((s: { key: string; n: number }) => [s.key, s.n])).toEqual([["published", 2], ["visited", 1], ["viewed", 1], ["replaced", 1], ["shop", 1]]);
    expect(j.funnel[1]).toMatchObject({ ofPrev: 50, ofPublished: 50 });
    const row = j.table.find((x: { id: string }) => x.id === P + "ja1");
    expect(row).toMatchObject({ partner: A + " имя", agent: "ivan", channel: "Кабинет", published: true, visits: 2, repeatVisits: 1, activeSec: 90, rooms: 1, replaces: 1, shop: 1, copied: true, link: `/try/${P}ja1/tour` });
    expect(row.lastVisitAt).toBeTruthy();
    expect(j.table[0].id).toBe(P + "ja1");   // сверху — со свежим визитом
    expect(JSON.stringify(j)).not.toContain(P + "ja3");
    expect(j.agentOptions.map((x: { label: string }) => x.label)).toEqual(["ivan", "petr"]);
    expect(j.partnerOptions.map((x: { id: string }) => x.id)).toEqual(expect.arrayContaining([A, B, T]));
  });

  ix("фильтр по сотруднику; потолок строк таблицы и «ещё N»; сводка считает все ссылки, а не показанные", async () => {
    const one = await json(`?partner=${A}&agent=${st.a2}`);
    expect(mine(one)).toEqual([P + "ja2"]);
    const cut = await json("?test=1&limit=2");
    expect(cut.table).toHaveLength(2);
    expect(cut.tableMore).toBe(cut.summary.links - 2);
    expect(cut.limits).toMatchObject({ table: 2, links: 5000 });
    expect(cut.funnel[0].n).toBe(5);
    expect(cut.truncated).toEqual({ links: false, visits: false });
  });

  ix("окно дат: ссылка, созданная раньше окна, в отчёт не входит", async () => {
    await pg`update trial_jobs set created_at = now() - interval '60 days' where id = ${P + "ja2"}`;
    expect(mine(await json())).toEqual([P + "ja1", P + "jb1"]);
    const from = new Date(Date.now() - 90 * 86_400_000).toISOString().slice(0, 10);
    expect(mine(await json(`?from=${from}`))).toEqual([P + "ja1", P + "ja2", P + "jb1"]);
  });

  ix("карточка ссылки: визиты по порядку, что смотрели/меняли/куда ушли, копирование; sid и IP наружу не идут; тестовую открыть можно; нет такой — 404", async () => {
    const r = await get(`?job=${P}ja1`, ownerCookie());          // хронологию визитов получает только владелец (Z149-s5)
    expect(r.status).toBe(200);
    const text = await r.text();
    const c = JSON.parse(text);
    expect(c).toMatchObject({ id: P + "ja1", partner: { id: A }, agent: "ivan", published: true, test: false, truncated: false });
    expect(c.copiedAt).toHaveLength(1);
    expect(c.visits).toHaveLength(2);
    expect(c.visits[0]).toMatchObject({ n: 1, device: "mobile", activeSec: 90 });
    expect(c.visits[0].events.map((e: { kind: string }) => e.kind)).toEqual(["room", "replace", "shop"]);
    expect(c.visits[0].events[1]).toMatchObject({ itemId: "sku-new", from: "sku-old" });
    expect(c.visits[0].events[2]).toMatchObject({ host: "shop.example" });
    expect(c.visits[1]).toMatchObject({ n: 2, device: "desktop", activeSec: null });
    expect(text).not.toContain("sid-aaa");
    expect(text).not.toMatch(/"(sid|ip|ua|userAgent)"/);
    const test = await get(`?job=${P}jt1`, ownerCookie());
    expect(test.status).toBe(200);
    expect((await test.json()).test).toBe(true);
    const none = await get(`?job=${P}net-takogo`);
    expect(none.status).toBe(404);
    expect(await none.json()).toEqual({ error: "not_found" });
    expect((await get(`?job=${P}ja1`, null)).status).toBe(404);   // без входа — как будто ручки нет
  });

  ix("карточка ссылки у сотрудника Админа (не владельца): свойства и числа есть, истории визитов и копирований НЕТ — режет сервер (Z149-s5)", async () => {
    for (const cookie of [staffCookie(), adminCookie()]) {      // второй администратор и cookie без телефона (прежний вид) — оба не владельцы
      const r = await get(`?job=${P}ja1`, cookie);
      expect(r.status).toBe(200);
      const text = await r.text();
      const c = JSON.parse(text);
      expect(c).toMatchObject({ id: P + "ja1", partner: { id: A }, published: true, visitsHidden: true, visitsTotal: 2, copiedTotal: 1 });
      expect(c.visits).toEqual([]);
      expect(c.copiedAt).toEqual([]);
      expect(text).not.toContain("shop.example");               // домен магазина — из истории действий, сотруднику не отдаётся
    }
    const own = JSON.parse(await (await get(`?job=${P}ja1`, ownerCookie())).text());
    expect(own.visitsHidden).toBeUndefined();
    expect(own.visits).toHaveLength(2);
  });

  ix("Админ = кабинет: по одной компании числа владельца и отчёта компании совпадают (ссылки, визиты, повторные, комнаты, магазин, время, дни)", async () => {
    const R = await import("@/lib/usage/partner-report");
    const adm = await json(`?partner=${A}`);
    const lk = await R.buildPartnerUsage({ partnerId: A, staffId: st.a1!, role: "admin" }, {});
    expect(adm.funnel[0].n).toBe(lk.summary.published);
    expect(adm.summary).toMatchObject({ visits: lk.summary.visits, repeatVisits: lk.summary.repeatVisits, rooms: lk.summary.rooms, withShop: lk.summary.withShop, withVisit: lk.summary.withVisit, published: lk.summary.published, medianActiveSec: lk.summary.medianActiveSec });
    expect(adm.days).toEqual(lk.days);
  });

  ix("общий фильтр: у каждого блока свой запрос, но условие «тест» — одно (scope.testWhere)", async () => {
    const S = await import("@/lib/usage/scope");
    const { sql } = await import("drizzle-orm");
    const r = (s: Parameters<typeof S.testWhere>[0]) => S.testWhere(s, sql`x.is_test`, sql`x.mode`);
    expect(r({ test: "all" })).toBeNull();
    expect(r({ test: "real" })).not.toBeNull();
    expect(r({ test: "test", partnerModeIsTest: true })).not.toBeNull();
  });
});
