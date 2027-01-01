import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { vectorFixture } from "./_partner-vector-fixture";

// Z4051 (план Астры №60, О4 «Права и сотрудники»): ОБЩАЯ приёмка прав кабинета партнёра на настоящей Postgres — одна матрица «роль × действие».
// Для каждой существующей роли (администратор, бухгалтер, агент без флагов, агент с /try, агент с API) в двух видах компании (работает / остановлена) сверяем
// ТРИ слоя друг с другом и с таблицей, записанной здесь словами, а не выведенной из кода: меню (`lkItemsFor(permsOfPartner)`), страницы (`requireLkPerm` — открылась или ушла на «дом»),
// ручки чтения и ручки записи (`/api/lk/*`: 401 / 403 `forbidden_role` | `forbidden_perm` | `company_stopped` / прошёл ворота). Записи шлём с НЕВЕРНЫМ или несуществующим телом/id:
// прошёл ворота = любой ответ кроме 401/403/429 (400, 404, 409) — ничего не создаётся и не меняется. Без TEST_DATABASE_URL тест пропускается (как остальные *-db).
// Кто кем закрыт сегодня (на main): «role» — старые ручки `gate({role:"admin"})`, «perm» — новые `requirePerm` / `gate({perm})` / `lkWriter(perm)`.
// Что добавят №049–059 (права изменения сотрудника, отзыва подключения, менеджер) — в матрицу не входит: их строки допишут их задачи.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkpm-";

let jar: string | undefined;
vi.mock("next/headers", () => ({ cookies: async () => ({ get: (name: string) => (jar && jar.startsWith(`${name}=`) ? { name, value: jar.slice(name.length + 1) } : undefined) }) }));
vi.mock("next/navigation", () => ({ redirect: (to: string) => { throw new Error(`REDIRECT:${to}`); } }));

let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
let M: Record<string, any>;

const ip = () => `203.0.113.${1 + Math.floor(Math.random() * 250)}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const BAD_ID = "x".repeat(22);   // по формату верный, в базе нет — «ворота прошёл» = 404
const BAD_STAFF = "999999999";

// Роли (порядок везде один): admin, accountant, agent (без флагов), agent+try, agent+api.
const ROLES = ["admin", "accountant", "agent", "agent+try", "agent+api"] as const;
type RoleKey = (typeof ROLES)[number];
const SPEC: Record<RoleKey, { role: "admin" | "accountant" | "agent"; can_try: boolean; can_api: boolean }> = {
  admin: { role: "admin", can_try: false, can_api: false },
  accountant: { role: "accountant", can_try: false, can_api: false },
  agent: { role: "agent", can_try: false, can_api: false },
  "agent+try": { role: "agent", can_try: true, can_api: false },
  "agent+api": { role: "agent", can_try: false, can_api: true },
};

type Who = { partnerId: string; staffId: number; cookie: string };
type Company = Record<RoleKey, Who> & { id: string; off: Who };
async function company(name: string, stopped: boolean): Promise<Company> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, stopped, phone) values (${id}, ${name}, 'live', ${stopped}, ${`7902${String(n).padStart(7, "0")}`})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'paid', 10)`;
  const mk = async (k: string, s: { role: string; can_try: boolean; can_api: boolean }, active = true): Promise<Who> => {
    const phone = `79${String(Math.floor(Math.random() * 1e9)).padStart(9, "0")}`;
    const [r] = await pg`insert into partner_staff (partner_id, phone, role, can_try, can_api, active, name) values (${id}, ${phone}, ${s.role}, ${s.can_try}, ${s.can_api}, ${active}, ${k}) returning id`;
    const staffId = Number(r!.id);
    return { partnerId: id, staffId, cookie: `${M.lk.LK_COOKIE}=${M.lk.signLkToken(staffId, Date.now())!}` };
  };
  const out = { id } as Company;
  for (const k of ROLES) out[k] = await mk(`${k}`, SPEC[k]);
  out.off = await mk("off", SPEC.admin, false);
  return out;
}

const H = (cookie: string | null, extra: Record<string, string> = {}) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra });
const get = (url: string, cookie: string | null) => new Request(`https://x.test${url}`, { headers: H(cookie) });
const send = (method: string, url: string, cookie: string | null, body: unknown) => new Request(`https://x.test${url}`, { method, headers: H(cookie), body: JSON.stringify(body) });

// Что ответила ручка: одно слово.
type X = "ok" | "role" | "perm" | "stop" | "401" | "rate" | string;
async function verdict(res: Response): Promise<X> {
  if (res.status === 401) return "401";
  if (res.status === 429) return "rate";
  if (res.status === 403) {
    const e = ((await res.json().catch(() => ({}))) as { error?: string }).error;
    return e === "forbidden_role" ? "role" : e === "forbidden_perm" ? "perm" : e === "company_stopped" ? "stop" : `403:${e}`;
  }
  return "ok";
}

type Op = { name: string; call: (cookie: string | null) => Promise<Response>; live: X[]; stopped: X[] };
const ALL = (x: X): X[] => ROLES.map(() => x);
const STOP = ALL("stop");
const ADM_ONLY_OLD: X[] = ["ok", "role", "role", "role", "role"];   // старые ручки: только администратор (`role: "admin"`), агент у них «не администратор»
const ADM_ONLY_PERM: X[] = ["ok", "perm", "perm", "perm", "perm"];  // новые ручки: только у администратора нужное право

const READS: Op[] = [
  { name: "GET plans", call: async (c) => M.plans.GET(get("/api/lk/plans", c)), live: ALL("ok"), stopped: ALL("ok") },
  { name: "GET limit", call: async (c) => M.limit.GET(get("/api/lk/limit", c)), live: ["ok", "ok", "perm", "perm", "perm"], stopped: ["ok", "ok", "perm", "perm", "perm"] },
  { name: "GET istoriya", call: async (c) => M.istoriya.GET(get("/api/lk/istoriya", c)), live: ["ok", "ok", "perm", "perm", "perm"], stopped: ["ok", "ok", "perm", "perm", "perm"] },
  { name: "GET otchet", call: async (c) => M.otchet.GET(get("/api/lk/otchet", c)), live: ["ok", "ok", "perm", "perm", "perm"], stopped: ["ok", "ok", "perm", "perm", "perm"] },
  { name: "GET podpiska", call: async (c) => M.podpiska.GET(get("/api/lk/podpiska", c)), live: ["ok", "ok", "perm", "perm", "perm"], stopped: ["ok", "ok", "perm", "perm", "perm"] },
  { name: "GET company", call: async (c) => M.company.GET(get("/api/lk/company", c)), live: ADM_ONLY_OLD, stopped: ADM_ONLY_OLD },
  { name: "GET keys", call: async (c) => M.keys.GET(get("/api/lk/keys", c)), live: ADM_ONLY_PERM, stopped: ADM_ONLY_PERM },
  { name: "GET me", call: async (c) => M.me.GET(get("/api/lk/me", c)), live: ALL("ok"), stopped: ALL("ok") },
];

const WRITES: Op[] = [
  { name: "POST company", call: async (c) => M.company.POST(send("POST", "/api/lk/company", c, {})), live: ADM_ONLY_OLD, stopped: STOP },
  { name: "POST staff", call: async (c) => M.staff.POST(send("POST", "/api/lk/staff", c, {})), live: ADM_ONLY_OLD, stopped: STOP },
  { name: "POST staff/{id}", call: async (c) => M.staffId.POST(send("POST", `/api/lk/staff/${BAD_STAFF}`, c, {}), ctx(BAD_STAFF)), live: ADM_ONLY_OLD, stopped: STOP },
  { name: "POST staff/{id}/code", call: async (c) => M.staffCode.POST(send("POST", `/api/lk/staff/${BAD_STAFF}/code`, c, {}), ctx(BAD_STAFF)), live: ADM_ONLY_PERM, stopped: STOP },
  { name: "POST keys", call: async (c) => M.keys.POST(send("POST", "/api/lk/keys", c, { label: "матрица", staffId: 999999999 })), live: ADM_ONLY_OLD, stopped: STOP },
  { name: "DELETE keys/{id}", call: async (c) => M.keyId.DELETE(send("DELETE", `/api/lk/keys/${BAD_ID}`, c, {}), ctx(BAD_ID)), live: ADM_ONLY_OLD, stopped: STOP },
  { name: "PUT webhook", call: async (c) => M.webhook.PUT(send("PUT", "/api/lk/webhook", c, { url: "https://example.com/lkpm-hook" })), live: ADM_ONLY_OLD, stopped: STOP },
  { name: "POST webhook (смена секрета)", call: async (c) => M.webhook.POST(send("POST", "/api/lk/webhook", c, {})), live: ADM_ONLY_OLD, stopped: STOP },
  { name: "POST limit/request", call: async (c) => M.topup.POST(send("POST", "/api/lk/limit/request", c, {})), live: ["ok", "ok", "perm", "perm", "perm"], stopped: STOP },
  { name: "PATCH plans/{id}", call: async (c) => M.plan.PATCH(send("PATCH", `/api/lk/plans/${BAD_ID}`, c, { label: "n" }), ctx(BAD_ID)), live: ["ok", "perm", "ok", "ok", "ok"], stopped: STOP },
  { name: "DELETE plans/{id}", call: async (c) => M.plan.DELETE(send("DELETE", `/api/lk/plans/${BAD_ID}`, c, {}), ctx(BAD_ID)), live: ADM_ONLY_PERM, stopped: STOP },
  { name: "POST plans/{id}/extend", call: async (c) => M.extend.POST(send("POST", `/api/lk/plans/${BAD_ID}/extend`, c, { expiresAt: "2030-01-01T00:00:00Z" }), ctx(BAD_ID)), live: ADM_ONLY_PERM, stopped: STOP },
  { name: "POST plans (загрузка в кабинете)", call: async (c) => M.plans.POST(send("POST", "/api/lk/plans", c, {})), live: ["ok", "perm", "perm", "ok", "perm"], stopped: STOP },
];

// Страницы кабинета: адрес пункта меню → модуль страницы. Открылась = функция страницы вернула разметку; закрыта = `redirect()` (в тесте он бросает REDIRECT:<куда>).
const PAGES: { href: string; load: () => Promise<{ default: (p: never) => Promise<unknown> }>; api: string }[] = [
  { href: "/lk/zadaniya", load: () => import("@/app/lk/(kabinet)/zadaniya/page"), api: "GET plans" },
  { href: "/lk/klyuchi", load: () => import("@/app/lk/(kabinet)/klyuchi/page"), api: "GET keys" },
  { href: "/lk/kompaniya", load: () => import("@/app/lk/(kabinet)/kompaniya/page"), api: "GET company" },
  { href: "/lk/limit", load: () => import("@/app/lk/(kabinet)/limit/page"), api: "GET limit" },
  { href: "/lk/istoriya", load: () => import("@/app/lk/(kabinet)/istoriya/page"), api: "GET istoriya" },
  { href: "/lk/otchet", load: () => import("@/app/lk/(kabinet)/otchet/page"), api: "GET otchet" },
  { href: "/lk/podpiska", load: () => import("@/app/lk/(kabinet)/podpiska/page"), api: "GET podpiska" },
];
async function pageOutcome(load: () => Promise<{ default: (p: never) => Promise<unknown> }>, cookie: string): Promise<string> {
  jar = cookie;
  try {
    await (await load()).default({ searchParams: Promise.resolve({}) } as never);
    return "open";
  } catch (e) {
    const m = /^REDIRECT:(.*)$/.exec((e as Error).message);
    if (m) return `→${m[1]}`;
    throw e;
  } finally {
    jar = undefined;
  }
}

// Куда уходит тот, кому страница закрыта: «дом» роли (`homeOf`); остановленной компании — «Задания».
const HOME_LIVE: Record<RoleKey, string> = { admin: "/lk/zadaniya", accountant: "/lk/limit", agent: "/lk/zadaniya", "agent+try": "/try", "agent+api": "/lk/zadaniya" };
// Меню ⇔ страница ⇔ чтение: одно исключение, записанное явно (решения директора №2 п. 8: остановленная компания ЧИТАЕТ ручками «Компанию» и «Ключи»,
// но в меню их нет и страницы закрыты). Сменится это — тест покраснеет и спросит, так ли задумано.
// Страницы, открытые остановленной компании (`readStopped: true`). Остальные её отправляют на «Задания»; а у читающих страниц без нужного права уход — на «дом» роли,
// и у агента с /try это `/try`: там остановленной компании показывают «компания остановлена» (`AgentGate kind="stopped"`), создать задание она не может.
const READ_STOPPED_PAGES = new Set(["/lk/zadaniya", "/lk/limit", "/lk/istoriya", "/lk/otchet", "/lk/podpiska"]);
const STOPPED_API_READ_BUT_NO_PAGE = new Set(["/lk/klyuchi:admin", "/lk/kompaniya:admin"]);

describe.skipIf(!URL)("права кабинета: одна матрица «роль × меню × страницы × чтение × запись» (real postgres)", () => {
  let live: Company;
  let stopped: Company;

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
    (globalThis as { React?: unknown }).React = await import("react");   // страницы кабинета — .tsx без автоматического JSX в vitest
    M = {
      plans: await import("@/app/api/lk/plans/route"),
      plan: await import("@/app/api/lk/plans/[id]/route"),
      extend: await import("@/app/api/lk/plans/[id]/extend/route"),
      limit: await import("@/app/api/lk/limit/route"),
      topup: await import("@/app/api/lk/limit/request/route"),
      istoriya: await import("@/app/api/lk/istoriya/route"),
      otchet: await import("@/app/api/lk/otchet/route"),
      podpiska: await import("@/app/api/lk/podpiska/route"),
      company: await import("@/app/api/lk/company/route"),
      staff: await import("@/app/api/lk/staff/route"),
      staffId: await import("@/app/api/lk/staff/[id]/route"),
      staffCode: await import("@/app/api/lk/staff/[id]/code/route"),
      keys: await import("@/app/api/lk/keys/route"),
      keyId: await import("@/app/api/lk/keys/[id]/route"),
      webhook: await import("@/app/api/lk/webhook/route"),
      me: await import("@/app/api/lk/me/route"),
      lk: await import("@/lib/lk/session"),
      auth: await import("@/lib/lk/auth"),
      menu: await import("@/components/lk/menu"),
      access: await import("@/lib/lk/menu-access"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from lk_login_links where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    jar = undefined;
  };
  beforeEach(async () => {
    await clean();
    live = await company("Живая", false);
    stopped = await company("Остановленная", true);
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const column = async (ops: Op[], c: () => Company, key: "live" | "stopped") => {
    const got: Record<string, X[]> = {};
    for (const op of ops) got[op.name] = await Promise.all(ROLES.map((r) => op.call(c()[r].cookie).then(verdict)));
    return { got, want: Object.fromEntries(ops.map((o) => [o.name, o[key]])) as Record<string, X[]> };
  };

  it("чтение: каждая ручка отвечает ролям ровно по таблице (работающая компания)", async () => {
    const { got, want } = await column(READS, () => live, "live");
    expect(got).toEqual(want);
  });

  it("чтение: остановленная компания читает то же, что и работающая (готовое), права ролей те же", async () => {
    const { got, want } = await column(READS, () => stopped, "stopped");
    expect(got).toEqual(want);
  });

  it("запись: работающая компания — каждая ручка пускает ровно тех, кого должна, остальным — свой отказ (role / perm)", async () => {
    const { got, want } = await column(WRITES, () => live, "live");
    expect(got).toEqual(want);
  });

  it("запись: остановленная компания — любое изменение любой роли 403 company_stopped (ни одна ручка не пропускает)", async () => {
    const { got, want } = await column(WRITES, () => stopped, "stopped");
    expect(got).toEqual(want);
  });

  it("выключенный сотрудник и вход без cookie — 401 на КАЖДОЙ ручке чтения и записи", async () => {
    for (const op of [...READS, ...WRITES]) {
      expect(await verdict(await op.call(live.off.cookie)), `${op.name}: выключенный`).toBe("401");
      expect(await verdict(await op.call(null)), `${op.name}: без входа`).toBe("401");
    }
  });

  it("роль и флаги берутся из базы на КАЖДОМ запросе: понизили админа — права пропали сразу; остановили сотрудника — 401", async () => {
    const a = live.admin;
    expect(await verdict(await M.keys.GET(get("/api/lk/keys", a.cookie)))).toBe("ok");
    await pg`update partner_staff set role = 'accountant' where id = ${a.staffId}`;
    expect(await verdict(await M.keys.GET(get("/api/lk/keys", a.cookie)))).toBe("perm");
    expect(await verdict(await M.limit.GET(get("/api/lk/limit", a.cookie)))).toBe("ok");
    await pg`update partner_staff set active = false where id = ${a.staffId}`;
    expect(await verdict(await M.limit.GET(get("/api/lk/limit", a.cookie)))).toBe("401");
    const t = live["agent+try"];
    expect(await verdict(await M.plans.POST(send("POST", "/api/lk/plans", t.cookie, {})))).toBe("ok");
    await pg`update partner_staff set can_try = false where id = ${t.staffId}`;
    expect(await verdict(await M.plans.POST(send("POST", "/api/lk/plans", t.cookie, {})))).toBe("perm");
  });

  it("меню = страницы = чтение: пункт виден ⇔ страница открывается ⇔ ручка чтения пускает (кроме записанного исключения остановленной компании)", async () => {
    const out: string[] = [];
    for (const [tag, comp] of [["live", live], ["stopped", stopped]] as const) {
      for (const r of ROLES) {
        const who = comp[r];
        const req = get("/api/lk/me", who.cookie);
        const partner = (await M.auth.staffOfRequest(req))!;
        const visible = new Set(M.menu.lkItemsFor(M.access.permsOfPartner(partner), partner.stopped).map((i: { href: string }) => i.href));
        for (const pg_ of PAGES) {
          const page = await pageOutcome(pg_.load, who.cookie);
          const api = await verdict(await READS.find((o) => o.name === pg_.api)!.call(who.cookie));
          const menuOn = visible.has(pg_.href);
          const want = menuOn ? "open" : `→${tag === "stopped" && !READ_STOPPED_PAGES.has(pg_.href) ? "/lk/zadaniya" : HOME_LIVE[r]}`;
          if (page !== want) out.push(`${tag}/${r} ${pg_.href}: меню ${menuOn ? "есть" : "нет"}, страница ${page}, ожидали ${want}`);
          const apiOpen = api === "ok";
          const exception = tag === "stopped" && STOPPED_API_READ_BUT_NO_PAGE.has(`${pg_.href}:${r}`);
          if (apiOpen !== (menuOn || exception)) out.push(`${tag}/${r} ${pg_.href}: меню ${menuOn ? "есть" : "нет"}, ручка ${api}${exception ? " (исключение)" : ""}`);
          if (exception && (menuOn || apiOpen === false)) out.push(`${tag}/${r} ${pg_.href}: исключение больше не нужно — убрать из STOPPED_API_READ_BUT_NO_PAGE`);
        }
      }
    }
    expect(out).toEqual([]);
  });

  it("«Инструкция для программиста»: страница вне группы — открыта тем, у кого docs.view в меню; остановленную и вошедшего без права уводит", async () => {
    const want: Record<RoleKey, string> = { admin: "open", accountant: "open", agent: "→/lk/zadaniya", "agent+try": "→/try", "agent+api": "open" };
    for (const r of ROLES) {
      expect(await pageOutcome(() => import("@/app/lk/dokumentaciya/page"), live[r].cookie), `live/${r}`).toBe(want[r]);
      const partner = (await M.auth.staffOfRequest(get("/api/lk/me", live[r].cookie)))!;
      const inMenu = M.menu.lkItemsFor(M.access.permsOfPartner(partner), false).some((i: { href: string }) => i.href === "/lk/dokumentaciya");
      expect(inMenu, `меню live/${r}`).toBe(want[r] === "open");
    }
    for (const r of ROLES) {
      const out = await pageOutcome(() => import("@/app/lk/dokumentaciya/page"), stopped[r].cookie);
      expect(out.startsWith("→"), `stopped/${r}: ${out}`).toBe(true);
      const partner = (await M.auth.staffOfRequest(get("/api/lk/me", stopped[r].cookie)))!;
      expect(M.menu.lkItemsFor(M.access.permsOfPartner(partner), true).some((i: { href: string }) => i.href === "/lk/dokumentaciya"), `меню stopped/${r}`).toBe(false);
    }
  });

  it("задания: агент видит и правит только СВОИ, администратор — все, бухгалтер только читает; чужая компания — 404 всем", async () => {
    const mkJob = async (partner: string, by: number | null): Promise<string> => {
      const id = `${P}j${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
      await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, result, result_version, result_expires_at, created_by_staff_id)
        values (${id}, 'done', 'image/png', 10, ${partner}, ${`ref-${n}`}, ${pg.json(vectorFixture() as never)}, 1, now() + interval '30 days', ${by})`;
      return id;
    };
    const agent = live["agent+try"];
    const mine = await mkJob(live.id, agent.staffId);
    const theirs = await mkJob(live.id, live.admin.staffId);
    const alien = await mkJob(stopped.id, stopped.admin.staffId);
    const patch = async (who: Who, id: string) => M.plan.PATCH(send("PATCH", `/api/lk/plans/${id}`, who.cookie, { label: "матрица" }), ctx(id));
    const status = async (who: Who, id: string) => (await patch(who, id)).status;
    // запись
    expect(await status(agent, mine), "агент правит своё").toBe(200);
    expect(await status(agent, theirs), "агент чужое в своей компании").toBe(403);
    expect(await status(live.admin, mine), "администратор правит любое").toBe(200);
    expect(await status(live.admin, theirs)).toBe(200);
    expect(await status(live.accountant, mine), "бухгалтер не правит (нет plans.edit)").toBe(403);
    for (const r of ROLES) expect(await status(live[r], alien), `чужая компания, ${r}`).toBe(r === "accountant" ? 403 : 404);   // бухгалтера останавливает ворота по праву раньше, чем смотрят задание
    // чтение: список
    const ids = async (who: Who) => ((await (await M.plans.GET(get("/api/lk/plans", who.cookie))).json()) as { items: { id: string }[] }).items.map((i) => i.id).sort();
    expect(await ids(agent), "список агента — только его").toEqual([mine]);
    expect(await ids(live.admin)).toEqual([mine, theirs].sort());
    expect(await ids(live.accountant)).toEqual([mine, theirs].sort());
    expect(await ids(live["agent+api"]), "агент без своих заданий — пусто").toEqual([]);
  });
});
