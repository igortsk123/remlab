import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { validPng } from "./_trial-helpers";
import { vectorFixture } from "./_partner-vector-fixture";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4226 (план Астры №049, «Права и сотрудники»): ОСТАНОВЛЕННАЯ КОМПАНИЯ — разрешённое чтение остаётся, изменения прекращаются. В отличие от `lk-stopped-readonly-db.test.ts`
// (страницы кабинета и чертёж под одной ролью) здесь — по РОЛЯМ (администратор, бухгалтер, агент) и по КАНАЛАМ (кабинет, ключи API, /try): права в `/api/lk/me`, чтение каждой роли,
// отказ на каждое изменение, снимок таблиц компании до и после всех попыток (ничего не изменилось, ничего не списано), остановка и снятие остановки на той же сессии и тех же ключах,
// другая компания не затронута. Ожидаемые права — литералами по контракту зоны А (`lib/access/roles.ts`), не выводятся из кода. Только при TEST_DATABASE_URL (пустая база).

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `lk-stopped-company-db-${process.pid}`);
const P = "stc";

type Lib = {
  me: typeof import("@/app/api/lk/me/route");
  list: typeof import("@/app/api/lk/plans/route");
  one: typeof import("@/app/api/lk/plans/[id]/route");
  ext: typeof import("@/app/api/lk/plans/[id]/extend/route");
  limit: typeof import("@/app/api/lk/limit/route");
  istoriya: typeof import("@/app/api/lk/istoriya/route");
  otchet: typeof import("@/app/api/lk/otchet/route");
  keys: typeof import("@/app/api/lk/keys/route");
  company: typeof import("@/app/api/lk/company/route");
  staff: typeof import("@/app/api/lk/staff/route");
  topup: typeof import("@/app/api/lk/limit/request/route");
  trial: typeof import("@/app/api/trial/route");
  papiPlans: typeof import("@/app/api/partner/v1/plans/route");
  papiOne: typeof import("@/app/api/partner/v1/plans/[id]/route");
  papiVec: typeof import("@/app/api/partner/v1/plans/[id]/vector/route");
  papiExt: typeof import("@/app/api/partner/v1/plans/[id]/extend/route");
  papiLimit: typeof import("@/app/api/partner/v1/limit/route");
  lk: typeof import("@/lib/lk/session");
  pkeys: typeof import("@/lib/partner-api/keys");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let ipN = 0;
let sizeSeq = 0;
const was: Record<string, string | undefined> = {};

type Company = { id: string };
type Staff = { id: number; cookie: string };
type Key = { key: string; id: string };

const ip = () => `10.4.${Math.floor(++ipN / 200)}.${ipN % 200}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const hd = (cookie: string | null, extra: Record<string, string> = {}) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra });
const U = "https://x.test";

async function company(o: { stopped?: boolean; size?: number } = {}): Promise<Company> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, stopped) values (${id}, ${id}, 'live', ${`${id}@stc-test.example`}, ${o.stopped ?? false})`;
  if ((o.size ?? 10) > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'paid', ${o.size ?? 10})`;
  return { id };
}
async function staff(c: Company, role: "admin" | "accountant" | "agent", o: { canTry?: boolean; canApi?: boolean } = {}): Promise<Staff> {
  const [s] = await pg`insert into partner_staff (partner_id, email, role, can_try, can_api) values (${c.id}, ${`${c.id}-${++n}@stc-test.example`}, ${role}, ${o.canTry ?? false}, ${o.canApi ?? false}) returning id`;
  const id = Number(s!.id);
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(id, Date.now())!}` };
}
async function apiKey(c: Company, staffId: number | null = null): Promise<Key> {
  const k = L.pkeys.newApiKey("test");
  await pg`insert into partner_keys (key_hash, partner_id, scopes, staff_id) values (${k.hash}, ${c.id}, ${["api"]}, ${staffId})`;
  return { key: k.key, id: k.hash.slice(0, 16) };
}
async function job(c: Company, by: number | null = null): Promise<string> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, created_by_staff_id, source_channel, result, result_version, result_expires_at)
    values (${id}, 'done', 'image/png', 10, ${c.id}, ${`ref-${n}`}, ${by}, 'lk', ${pg.json(vectorFixture() as never)}, 1, now() + interval '30 days')`;
  return id;
}
const setStopped = (c: Company, v: boolean) => pg`update partners set stopped = ${v} where id = ${c.id}`;

/** Всё, что компания хранит: задания, журнал пакета, сотрудники, ключи, сама компания — одним снимком для сравнения «до» и «после». */
async function snap(c: Company): Promise<Record<string, string[]>> {
  const grab = async (q: Promise<{ r: unknown }[]>) => (await q).map((x) => JSON.stringify(x.r)).sort();
  return {
    jobs: await grab(pg`select to_jsonb(t) as r from trial_jobs t where partner_id = ${c.id}`),
    ledger: await grab(pg`select to_jsonb(l) - 'at' - 'created_at' as r from partner_limit_ledger l where partner_id = ${c.id}`),
    staff: await grab(pg`select to_jsonb(s) as r from partner_staff s where partner_id = ${c.id}`),
    keys: await grab(pg`select to_jsonb(k) as r from partner_keys k where partner_id = ${c.id}`),
    partner: await grab(pg`select to_jsonb(p) as r from partners p where id = ${c.id}`),
  };
}
const balance = async (c: Company) => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${c.id}`)[0]!.n);

const body = (m: string, url: string, b: unknown, cookie: string | null) => new Request(`${U}${url}`, { method: m, headers: hd(cookie), body: JSON.stringify(b) });
const get = (f: (r: Request) => Promise<Response>, url: string, cookie: string | null) => f(new Request(`${U}${url}`, { headers: hd(cookie) }));
const form = () => {
  const fd = new FormData();
  fd.append("file", new Blob([new Uint8Array(validPng(2048 + ++sizeSeq))]), "plan.png");
  return fd;
};
const lkUpload = (cookie: string | null) => L.list.POST(new Request(`${U}/api/lk/plans`, { method: "POST", body: form(), headers: { "x-forwarded-for": ip(), origin: U, ...(cookie ? { cookie } : {}) } }));
const tryUpload = (cookie: string | null) => L.trial.POST(new Request(`${U}/api/trial`, { method: "POST", body: form(), headers: { "x-forwarded-for": ip(), origin: U, ...(cookie ? { cookie } : {}) } }));
const apiUpload = (key: string | null) => {
  const fd = form();
  fd.append("externalRef", `obj-${++n}`);
  return L.papiPlans.POST(new Request("http://app/api/partner/v1/plans", { method: "POST", body: fd, headers: { "x-forwarded-for": ip(), ...(key ? { authorization: `Bearer ${key}` } : {}) } }));
};
const apiGet = (f: (r: Request, c: { params: Promise<{ id: string }> }) => Promise<Response>, url: string, id: string, key: string) =>
  f(new Request(`http://app${url}`, { headers: { "x-forwarded-for": ip(), authorization: `Bearer ${key}` } }), ctx(id));
const errOf = async (r: Response): Promise<[number, unknown]> => [r.status, ((await r.json().catch(() => ({}))) as { error?: string }).error];

const ALL_PERMS = ["company.manage", "staff.manage", "keys.company", "finance.view", "finance.invoice", "balance.can_generate", "plans.create.try", "plans.create.lk", "plans.create.api",
  "plans.view.all", "plans.view.own", "plans.edit", "plans.extend", "plans.revoke", "docs.view"];

const me = async (cookie: string) => (await (await get(L.me.GET, "/api/lk/me", cookie)).json()) as { readOnly: boolean; perms: string[]; role: string };

describe.skipIf(!URL)("остановленная компания: чтение остаётся, изменения прекращаются — по ролям и каналам (real postgres)", () => {
  beforeAll(async () => {
    vi.setConfig({ testTimeout: 30_000 });
    dbLock = await lockTrialDb(URL!);
    for (const k of ["DATABASE_URL", "TRIAL_DIR", "PARTNER_API", "TRY_LOGIN", "TRIAL_KEY_SECRET", "TRIAL_OWN_KEY"]) was[k] = process.env[k];
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.PARTNER_API = "1";
    process.env.TRY_LOGIN = "1";
    process.env.TRIAL_KEY_SECRET = Buffer.alloc(32, 7).toString("base64");
    process.env.TRIAL_OWN_KEY = "o".repeat(40);                                    // от него зависит подпись входа в кабинет; заголовок обхода тест не шлёт
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      me: await import("@/app/api/lk/me/route"),
      list: await import("@/app/api/lk/plans/route"),
      one: await import("@/app/api/lk/plans/[id]/route"),
      ext: await import("@/app/api/lk/plans/[id]/extend/route"),
      limit: await import("@/app/api/lk/limit/route"),
      istoriya: await import("@/app/api/lk/istoriya/route"),
      otchet: await import("@/app/api/lk/otchet/route"),
      keys: await import("@/app/api/lk/keys/route"),
      company: await import("@/app/api/lk/company/route"),
      staff: await import("@/app/api/lk/staff/route"),
      topup: await import("@/app/api/lk/limit/request/route"),
      trial: await import("@/app/api/trial/route"),
      papiPlans: await import("@/app/api/partner/v1/plans/route"),
      papiOne: await import("@/app/api/partner/v1/plans/[id]/route"),
      papiVec: await import("@/app/api/partner/v1/plans/[id]/vector/route"),
      papiExt: await import("@/app/api/partner/v1/plans/[id]/extend/route"),
      papiLimit: await import("@/app/api/partner/v1/limit/route"),
      lk: await import("@/lib/lk/session"),
      pkeys: await import("@/lib/partner-api/keys"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    for (const [k, v] of Object.entries(was)) { if (v === undefined) delete process.env[k]; else process.env[k] = v; }
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true }).catch(() => undefined);
  });

  it("права на одной и той же сессии: у действующей компании полные, у остановленной — только чтение (по ролям, литералами); сняли остановку — права вернулись без нового входа", async () => {
    const a = await company();
    const adm = await staff(a, "admin");
    const acc = await staff(a, "accountant");
    const agent = await staff(a, "agent", { canTry: true, canApi: true });
    const bare = await staff(a, "agent");
    const live = [await me(adm.cookie), await me(acc.cookie), await me(agent.cookie), await me(bare.cookie)];
    expect(live.map((x) => x.readOnly)).toEqual([false, false, false, false]);
    expect(live[0]!.perms).toEqual(ALL_PERMS);
    expect(live[1]!.perms).toEqual(["finance.view", "finance.invoice", "balance.can_generate", "plans.view.all", "docs.view"]);
    expect(live[2]!.perms).toEqual(["balance.can_generate", "plans.view.own", "plans.edit", "plans.create.try", "plans.create.lk", "plans.create.api", "docs.view"]);
    await setStopped(a, true);
    const stopped = [await me(adm.cookie), await me(acc.cookie), await me(agent.cookie), await me(bare.cookie)];
    expect(stopped.map((x) => x.readOnly)).toEqual([true, true, true, true]);
    expect(stopped.map((x) => x.role)).toEqual(["admin", "accountant", "agent", "agent"]);   // войти и видеть себя остановленные могут
    expect(stopped[0]!.perms).toEqual(["finance.view", "plans.view.all", "plans.view.own", "docs.view"]);
    expect(stopped[1]!.perms).toEqual(["finance.view", "plans.view.all", "docs.view"]);
    expect(stopped[2]!.perms).toEqual(["plans.view.own", "docs.view"]);
    expect(stopped[3]!.perms).toEqual(["plans.view.own"]);
    await setStopped(a, false);
    expect(await me(adm.cookie)).toMatchObject({ readOnly: false, perms: ALL_PERMS });
  });

  it("чтение остаётся у каждой роли по её правам: администратор и бухгалтер — лимит, история, отчёт, задания (200); агент — только свои задания, деньги закрыты как и до остановки; без входа — 401", async () => {
    const a = await company();
    const adm = await staff(a, "admin");
    const acc = await staff(a, "accountant");
    const agent = await staff(a, "agent", { canTry: true });
    const mine = await job(a, agent.id);
    const other = await job(a, adm.id);
    const reads: [string, (r: Request) => Promise<Response>][] = [["/api/lk/limit", L.limit.GET], ["/api/lk/istoriya", L.istoriya.GET], ["/api/lk/otchet", L.otchet.GET], ["/api/lk/plans", L.list.GET]];
    const statuses = async (cookie: string | null) => Promise.all(reads.map(async ([u, f]) => (await get(f, u, cookie)).status));
    const liveAgent = await statuses(agent.cookie);
    type Listed = { readOnly: boolean; items: { id: string; canRevoke: boolean; canExtend: boolean; canVector: boolean }[] };
    const listed = async (cookie: string) => (await (await get(L.list.GET, "/api/lk/plans", cookie)).json()) as Listed;
    const liveList = await listed(adm.cookie);
    expect(liveList.readOnly).toBe(false);
    expect(liveList.items.map((x) => [x.canRevoke, x.canExtend, x.canVector])).toEqual([[true, true, true], [true, true, true]]);
    await setStopped(a, true);
    const stoppedList = await listed(adm.cookie);                                   // готовое открывается, снять и продлить — кнопок нет
    expect(stoppedList.readOnly).toBe(true);
    expect(stoppedList.items.map((x) => [x.canRevoke, x.canExtend, x.canVector])).toEqual([[false, false, true], [false, false, true]]);
    expect(await statuses(adm.cookie)).toEqual([200, 200, 200, 200]);
    expect(await statuses(acc.cookie)).toEqual([200, 200, 200, 200]);
    expect(await statuses(agent.cookie)).toEqual(liveAgent);                        // остановка не открыла агенту деньги и не закрыла задания
    expect(liveAgent).toEqual([403, 403, 403, 200]);
    expect(await statuses(null)).toEqual([401, 401, 401, 401]);
    const ids = async (cookie: string) => ((await (await get(L.list.GET, "/api/lk/plans", cookie)).json()) as { items: { id: string }[] }).items.map((x) => x.id).sort();
    expect(await ids(agent.cookie)).toEqual([mine]);                                // агент видит только своё и после остановки
    expect(await ids(adm.cookie)).toEqual([mine, other].sort());
    expect(await ids(acc.cookie)).toEqual([mine, other].sort());
  });

  it("изменения прекращаются у каждой роли и в каждом ручке кабинета: 403 (у администратора — company_stopped), а снимок заданий, журнала пакета, сотрудников, ключей и самой компании после всех попыток — тот же", async () => {
    const a = await company();
    const adm = await staff(a, "admin");
    const acc = await staff(a, "accountant");
    const agent = await staff(a, "agent", { canTry: true, canApi: true });
    const mine = await job(a, agent.id);
    const id = await job(a, adm.id);
    await apiKey(a);
    await setStopped(a, true);
    const before = await snap(a);
    const attempts = (cookie: string, own: string): [string, Promise<Response>][] => [
      ["загрузка в кабинете", lkUpload(cookie)],
      ["/try", tryUpload(cookie)],
      ["правка номера", L.one.PATCH(body("PATCH", `/api/lk/plans/${own}`, { label: "x" }, cookie), ctx(own))],
      ["снятие", L.one.DELETE(body("DELETE", `/api/lk/plans/${own}`, {}, cookie), ctx(own))],
      ["продление", L.ext.POST(body("POST", `/api/lk/plans/${own}/extend`, {}, cookie), ctx(own))],
      ["счёт на пакет", L.topup.POST(body("POST", "/api/lk/limit/request", { qty: 10, name: "ООО Ромашка", inn: "7707083893" }, cookie))],
      ["сотрудник", L.staff.POST(body("POST", "/api/lk/staff", { phone: "+7 913 000-00-55", role: "agent" }, cookie))],
      ["ключ", L.keys.POST(body("POST", "/api/lk/keys", { label: "x" }, cookie))],
      ["реквизиты", L.company.POST(body("POST", "/api/lk/company", { name: "Новое имя" }, cookie))],
    ];
    for (const [who, cookie, own] of [["администратор", adm.cookie, id], ["бухгалтер", acc.cookie, id], ["агент", agent.cookie, mine]] as const) {
      for (const [what, r] of attempts(cookie, own)) {
        const [status, error] = await errOf(await r);
        expect([who, what, status]).toEqual([who, what, 403]);
        if (who === "администратор") expect([what, error]).toEqual([what, "company_stopped"]);
        else expect([what, ["company_stopped", "forbidden_perm"].includes(String(error))]).toEqual([what, true]);
      }
    }
    expect(await snap(a)).toEqual(before);
    expect(await balance(a)).toBe(10);
  });

  it("ключи API остановленной компании (ключ компании и личный ключ агента): готовое читается (статус, чертёж, остаток у ключа компании); загрузка и продление — 403 company_stopped, ничего не создано и не списано; выдуманный ключ — по-прежнему 401", async () => {
    const a = await company();
    const agent = await staff(a, "agent", { canTry: true, canApi: true });
    const ck = await apiKey(a);
    const ak = await apiKey(a, agent.id);
    const byAgent = await job(a, agent.id);
    const any = await job(a, null);
    await setStopped(a, true);
    const before = await snap(a);
    expect((await apiGet(L.papiLimit.GET as never, "/api/partner/v1/limit", "x", ck.key)).status).toBe(200);
    expect((await apiGet(L.papiOne.GET, `/api/partner/v1/plans/${any}`, any, ck.key)).status).toBe(200);
    expect((await apiGet(L.papiVec.GET, `/api/partner/v1/plans/${any}/vector`, any, ck.key)).status).toBe(200);
    expect((await apiGet(L.papiOne.GET, `/api/partner/v1/plans/${byAgent}`, byAgent, ak.key)).status).toBe(200);
    expect((await apiGet(L.papiVec.GET, `/api/partner/v1/plans/${byAgent}/vector`, byAgent, ak.key)).status).toBe(200);
    for (const k of [ck.key, ak.key]) {
      expect(await errOf(await apiUpload(k))).toEqual([403, "company_stopped"]);
      expect(await errOf(await L.papiExt.POST(new Request(`http://app/api/partner/v1/plans/${byAgent}/extend`, { method: "POST", headers: { "x-forwarded-for": ip(), authorization: `Bearer ${k}` } }), ctx(byAgent)))).toEqual([403, "company_stopped"]);
    }
    expect((await apiUpload("rl_test_" + "z".repeat(43))).status).toBe(401);       // не остановка, а неверный ключ
    expect((await apiUpload(null)).status).toBe(401);
    expect(await snap(a)).toEqual(before);
  });

  it("остановили и сняли остановку посреди работы, без нового входа и нового ключа: до — принимает (−1), на остановке — отказ и остаток прежний, после — снова принимает; правка номера так же; чужая компания всё время работает", async () => {
    const a = await company({ size: 10 });
    const b = await company({ size: 10 });
    const adm = await staff(a, "admin");
    const bAdm = await staff(b, "admin");
    const k = await apiKey(a);
    const bKey = await apiKey(b);
    const mineJob = await job(a, adm.id);
    const label = async () => (await pg`select partner_label from trial_jobs where id = ${mineJob}`)[0]!.partner_label as string | null;
    const patch = (l: string) => L.one.PATCH(body("PATCH", `/api/lk/plans/${mineJob}`, { label: l }, adm.cookie), ctx(mineJob));
    expect((await apiUpload(k.key)).status).toBe(201);
    expect((await patch("до")).status).toBe(200);
    expect([await balance(a), await label()]).toEqual([9, "до"]);
    await setStopped(a, true);
    expect(await errOf(await apiUpload(k.key))).toEqual([403, "company_stopped"]);
    expect(await errOf(await patch("во время остановки"))).toEqual([403, "company_stopped"]);
    expect(await errOf(await lkUpload(adm.cookie))).toEqual([403, "company_stopped"]);
    expect([await balance(a), await label()]).toEqual([9, "до"]);
    expect((await apiUpload(bKey.key)).status).toBe(201);                           // компания B: остановка A её не касается
    expect((await lkUpload(bAdm.cookie)).status).toBe(201);
    expect(await me(bAdm.cookie)).toMatchObject({ readOnly: false, perms: ALL_PERMS });
    expect(await balance(b)).toBe(8);
    await setStopped(a, false);
    expect((await apiUpload(k.key)).status).toBe(201);
    expect((await patch("после")).status).toBe(200);
    expect([await balance(a), await label()]).toEqual([8, "после"]);
  });

  it("/try и загрузка в кабинете: остановленная компания — 403 company_stopped (не «войдите»), задания и списания нет; без входа по-прежнему 401; действующая компания принимает", async () => {
    const a = await company({ stopped: true });
    const b = await company();
    const adm = await staff(a, "admin");
    const bAdm = await staff(b, "admin");
    const before = await snap(a);
    expect(await errOf(await tryUpload(adm.cookie))).toEqual([403, "company_stopped"]);
    expect(await errOf(await lkUpload(adm.cookie))).toEqual([403, "company_stopped"]);
    expect((await tryUpload(null)).status).toBe(401);
    expect((await lkUpload(null)).status).toBe(401);
    expect(await snap(a)).toEqual(before);
    expect((await tryUpload(bAdm.cookie)).status).toBe(201);
    expect((await lkUpload(bAdm.cookie)).status).toBe(201);
    expect(await balance(b)).toBe(8);
  });
});
