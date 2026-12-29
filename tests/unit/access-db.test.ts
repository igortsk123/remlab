import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Агент компании и права (Z177 зона А) на НАСТОЯЩЕЙ Postgres: миграция 095 дважды подряд; агент с флагами (добавить, сменить, флаги не у агента — нельзя);
// личный ключ агента — принимается, пока агент активен и с правом API; снять флаг/остановить — ключ не принимается; отзыв постоянного кода закрывает открытые входы;
// агенту ворота администратора и ключи компании закрыты; jobScopeSql/jobAccess — агенту только свои задания, чужой компании — 404; /api/lk/me.
// Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const P = "acz-";

type Lib = {
  staff: typeof import("@/app/api/lk/staff/route");
  one: typeof import("@/app/api/lk/staff/[id]/route");
  code: typeof import("@/app/api/lk/staff/[id]/code/route");
  keysR: typeof import("@/app/api/lk/keys/route");
  me: typeof import("@/app/api/lk/me/route");
  lk: typeof import("@/lib/lk/session");
  auth: typeof import("@/lib/lk/auth");
  keys: typeof import("@/lib/lk/keys");
  papi: typeof import("@/lib/partner-api/keys");
  ak: typeof import("@/lib/access/keys");
  actor: typeof import("@/lib/access/actor");
  jobs: typeof import("@/lib/access/jobs");
  st: typeof import("@/lib/access/staff");
  co: typeof import("@/lib/lk/company");
  apiLimit: typeof import("@/app/api/partner/v1/limit/route");
  apiPlans: typeof import("@/app/api/partner/v1/plans/route");
  apiPlan: typeof import("@/app/api/partner/v1/plans/[id]/route");
  apiPing: typeof import("@/app/api/partner/v1/ping/route");
  apiExt: typeof import("@/app/api/partner/v1/plans/[id]/extend/route");
  apiVec: typeof import("@/app/api/partner/v1/plans/[id]/vector/route");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let initFiles: string[] = [];
const initDir = path.join(process.cwd(), "db/init");

const ip = () => `192.0.2.${1 + Math.floor(Math.random() * 250)}`;
const hdr = (cookie: string | null) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}) });
const tokenOf = (staffId: number, at = Date.now()) => `${L.lk.LK_COOKIE}=${L.lk.signLkToken(staffId, at)!}`;
const post = <T extends (req: Request, ctx: { params: Promise<{ id: string }> }) => Promise<Response>>(h: T, url: string, cookie: string | null, id: number, body: unknown = {}) =>
  h(new Request(url, { method: "POST", headers: hdr(cookie), body: JSON.stringify(body) }), { params: Promise.resolve({ id: String(id) }) });
const addSt = (cookie: string, body: unknown) => L.staff.POST(new Request("https://x.test/api/lk/staff", { method: "POST", headers: hdr(cookie), body: JSON.stringify(body) }));
const newKey = (cookie: string, body: unknown) => L.keysR.POST(new Request("https://x.test/api/lk/keys", { method: "POST", headers: hdr(cookie), body: JSON.stringify(body) }));
const apiReq = (key: string) => new Request("https://x.test/api/partner/v1/plans", { headers: { authorization: `Bearer ${key}`, "x-forwarded-for": ip() } });

async function make(): Promise<{ id: string; adminId: number; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode) values (${id}, ${"Партнёр " + id}, 'test')`;
  const [s] = await pg`insert into partner_staff (partner_id, phone, role, name) values (${id}, ${"7911" + String(1000000 + n)}, 'admin', 'Анна К.') returning id`;
  return { id, adminId: Number(s!.id), cookie: tokenOf(Number(s!.id)) };
}
async function agent(partnerId: string, canTry: boolean, canApi: boolean): Promise<number> {
  const [s] = await pg`insert into partner_staff (partner_id, phone, role, name, can_try, can_api)
    values (${partnerId}, ${"7912" + String(1000000 + ++n)}, 'agent', 'Пётр', ${canTry}, ${canApi}) returning id`;
  return Number(s!.id);
}
async function job(id: string, partnerId: string | null, by: number | null) {
  await pg`insert into trial_jobs (id, status, partner_id, edit_key_hash, input_mime, input_bytes, created_by_staff_id, source_channel)
    values (${P + id}, 'done', ${partnerId}, ${"h".repeat(64)}, 'image/png', 10, ${by}, ${partnerId ? "lk" : "public"})`;
}

describe.skipIf(!URL)("агент компании и права — Z177 зона А (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = "o".repeat(40);
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    initFiles = (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort();
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of initFiles) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      staff: await import("@/app/api/lk/staff/route"),
      one: await import("@/app/api/lk/staff/[id]/route"),
      code: await import("@/app/api/lk/staff/[id]/code/route"),
      keysR: await import("@/app/api/lk/keys/route"),
      me: await import("@/app/api/lk/me/route"),
      lk: await import("@/lib/lk/session"),
      auth: await import("@/lib/lk/auth"),
      keys: await import("@/lib/lk/keys"),
      papi: await import("@/lib/partner-api/keys"),
      ak: await import("@/lib/access/keys"),
      actor: await import("@/lib/access/actor"),
      jobs: await import("@/lib/access/jobs"),
      st: await import("@/lib/access/staff"),
      co: await import("@/lib/lk/company"),
      apiLimit: await import("@/app/api/partner/v1/limit/route"),
      apiPlans: await import("@/app/api/partner/v1/plans/route"),
      apiPlan: await import("@/app/api/partner/v1/plans/[id]/route"),
      apiPing: await import("@/app/api/partner/v1/ping/route"),
      apiExt: await import("@/app/api/partner/v1/plans/[id]/extend/route"),
      apiVec: await import("@/app/api/partner/v1/plans/[id]/vector/route"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("миграция 095 — повторно без ошибок; старые задания размечены по каналу", async () => {
    expect(initFiles).toContain("095-partner-agent.sql");
    const sqlText = await fs.readFile(path.join(initDir, "095-partner-agent.sql"), "utf8");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      await tx.unsafe(sqlText);
      await tx.unsafe(sqlText);
    });
    const p = await make();
    await expect(pg`insert into partner_staff (partner_id, phone, role) values (${p.id}, '79990000000', 'owner')`).rejects.toThrow(/partner_staff_role_check/);
    await pg`insert into trial_jobs (id, status, partner_id, partner_ref, edit_key_hash, input_mime, input_bytes) values (${P + "old-lk"}, 'done', ${p.id}, 'lk-1', ${"h".repeat(64)}, 'image/png', 1),
      (${P + "old-api"}, 'done', ${p.id}, 'crm-7', ${"h".repeat(64)}, 'image/png', 1), (${P + "old-pub"}, 'done', null, null, ${"h".repeat(64)}, 'image/png', 1)`;
    await pg.unsafe(sqlText);
    const r = await pg`select id, source_channel from trial_jobs where id like ${P + "old-%"} order by id`;
    expect(r.map((x) => [x.id, x.source_channel])).toEqual([[P + "old-api", "api"], [P + "old-lk", "lk"], [P + "old-pub", "public"]]);
    await expect(pg`update trial_jobs set source_channel = 'fax' where id = ${P + "old-lk"}`).rejects.toThrow();
  });

  it("агент: добавить с флагами (без флагов — /try да, API нет); флаги не у агента — 400; смена роли снимает флаги", async () => {
    const p = await make();
    expect((await addSt(p.cookie, { phone: "+7 913 000-00-01", name: "Агент 1", role: "agent", canApi: true })).status).toBe(201);
    expect((await addSt(p.cookie, { phone: "+7 913 000-00-02", name: "Агент 2", role: "agent" })).status).toBe(201);
    expect((await addSt(p.cookie, { phone: "+7 913 000-00-03", role: "agent", canTry: "да" })).status).toBe(400);
    const data = (await L.co.companyData(p.id))!;
    const a1 = data.staff.find((s) => s.name === "Агент 1")!, a2 = data.staff.find((s) => s.name === "Агент 2")!;
    expect([a1.role, a1.canTry, a1.canApi, a2.canTry, a2.canApi]).toEqual(["agent", true, true, true, false]);
    expect((await post(L.one.POST, `https://x.test/api/lk/staff/${a2.id}`, p.cookie, a2.id, { canTry: false, canApi: true })).status).toBe(200);
    expect((await post(L.one.POST, `https://x.test/api/lk/staff/${a2.id}`, p.cookie, a2.id, { role: "accountant", canApi: true })).status).toBe(400);
    expect((await post(L.one.POST, `https://x.test/api/lk/staff/${a2.id}`, p.cookie, a2.id, { role: "accountant" })).status).toBe(200);
    const [row] = await pg`select role, can_try, can_api from partner_staff where id = ${a2.id}`;
    expect([row!.role, row!.can_try, row!.can_api]).toEqual(["accountant", false, false]);
  });

  it("вход агента: роль для старых экранов — accountant, настоящая — agent; ворота администратора и ключи компании — закрыты; /api/lk/me", async () => {
    const p = await make();
    const ag = await agent(p.id, true, false);
    const s = (await L.auth.partnerOfRequest(new Request("https://x.test/", { headers: { cookie: tokenOf(ag) } })))!;
    expect([s.role, s.staffRole, s.canTry, s.canApi]).toEqual(["accountant", "agent", true, false]);
    expect((await addSt(tokenOf(ag), { phone: "+7 913 000-00-09", role: "agent" })).status).toBe(403);
    const kl = await L.keysR.GET(new Request("https://x.test/api/lk/keys", { headers: { cookie: tokenOf(ag) } }));
    expect([kl.status, ((await kl.json()) as { error: string }).error]).toEqual([403, "forbidden_perm"]);
    expect((await newKey(tokenOf(ag), { label: "мой" })).status).toBe(403);
    const me = await L.me.GET(new Request("https://x.test/api/lk/me", { headers: { cookie: tokenOf(ag) } }));
    const mj = (await me.json()) as { role: string; home: string; perms: string[]; partner: { id: string } };
    expect([me.status, mj.role, mj.home, mj.partner.id, mj.perms.includes("finance.view"), mj.perms.includes("plans.create.try")]).toEqual([200, "agent", "/try", p.id, false, true]);
    expect((await L.me.GET(new Request("https://x.test/api/lk/me"))).status).toBe(401);
    const adm = (await L.me.GET(new Request("https://x.test/api/lk/me", { headers: { cookie: p.cookie } })));
    expect(((await adm.json()) as { role: string }).role).toBe("admin");
  });

  it("Z177-n37 (директор 29.12): личный ключ агента открывает только ЕГО задания — чужое той же компании 403 forbidden_perm (статус, чертёж, продление; ничего не списано); ключ компании — все; чужая компания 404", async () => {
    const p = await make();
    const a1 = await agent(p.id, false, true);
    const a2 = await agent(p.id, false, true);
    const k1 = ((await (await newKey(p.cookie, { label: "A1", staffId: a1 })).json()) as { key: string }).key;
    const k2 = ((await (await newKey(p.cookie, { label: "A2", staffId: a2 })).json()) as { key: string }).key;
    const kc = ((await (await newKey(p.cookie, { label: "компания" })).json()) as { key: string }).key;
    const other = await make();
    const ko = ((await (await newKey(other.cookie, { label: "чужая" })).json()) as { key: string }).key;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${p.id}, 'paid', 5)`;
    const tail = "scope1".padEnd(18, "x");
    await job(tail, p.id, a1);
    const id = P + tail;
    const ctx = { params: Promise.resolve({ id }) };
    const rq = (m: string, u: string, k: string, body?: BodyInit) => new Request(`https://x.test/api/partner/v1${u}`, { method: m, body, headers: { authorization: `Bearer ${k}`, "x-forwarded-for": ip() } });
    const codeOf = async (r: Response) => [r.status, ((await r.json()) as { error?: string }).error ?? "ok"];
    const balance = async () => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${p.id}`)[0]!.n);
    // статус: свой — 200, чужой агент — 403, ключ компании — 200, чужая компания — 404
    expect((await L.apiPlan.GET(rq("GET", `/plans/${id}`, k1), ctx)).status).toBe(200);
    expect(await codeOf(await L.apiPlan.GET(rq("GET", `/plans/${id}`, k2), ctx))).toEqual([403, "forbidden_perm"]);
    expect((await L.apiPlan.GET(rq("GET", `/plans/${id}`, kc), ctx)).status).toBe(200);
    expect(await codeOf(await L.apiPlan.GET(rq("GET", `/plans/${id}`, ko), ctx))).toEqual([404, "not_found"]);
    // чертёж: у чужого агента — 403 до всякой выдачи; у автора — своя проверка готовности (чертежа в тесте нет)
    expect(await codeOf(await L.apiVec.GET(rq("GET", `/plans/${id}/vector`, k2), ctx))).toEqual([403, "forbidden_perm"]);
    expect((await codeOf(await L.apiVec.GET(rq("GET", `/plans/${id}/vector`, k1), ctx)))[1]).not.toBe("forbidden_perm");
    expect(await codeOf(await L.apiVec.GET(rq("GET", `/plans/${id}/vector`, ko), ctx))).toEqual([404, "not_found"]);
    // продление (Z177-n46, директор 29.12): личный ключ агента НЕ продлевает — ни своё, ни чужое: 403 forbidden_perm, ничего не списано; чужая компания — 404
    expect(await balance()).toBe(5);
    expect(await codeOf(await L.apiExt.POST(rq("POST", `/plans/${id}/extend`, k2), ctx))).toEqual([403, "forbidden_perm"]);
    expect(await codeOf(await L.apiExt.POST(rq("POST", `/plans/${id}/extend`, k1), ctx))).toEqual([403, "forbidden_perm"]);   // автор-агент — тоже нет
    expect(await codeOf(await L.apiExt.POST(rq("POST", `/plans/${id}/extend`, ko), ctx))).toEqual([404, "not_found"]);
    expect(await balance()).toBe(5);
    expect((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${p.id} and kind = 'extend'`)[0]!.n).toBe(0);
  });

  it("Z177-n46: продлевает только ключ компании (право plans.extend, lib/access/roles.ts) — 200 и −1; агент личным ключом — 403, ничего не списано; бухгалтер — права нет", async () => {
    const p = await make();
    const a1 = await agent(p.id, false, true);
    const k1 = ((await (await newKey(p.cookie, { label: "A1", staffId: a1 })).json()) as { key: string }).key;
    const kc = ((await (await newKey(p.cookie, { label: "компания" })).json()) as { key: string }).key;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${p.id}, 'paid', 5)`;
    const tail = "ext46".padEnd(18, "x");
    await job(tail, p.id, a1);
    const id = P + tail;
    await pg`update trial_jobs set result_expires_at = now() + interval '30 days' where id = ${id}`;
    const ctx = { params: Promise.resolve({ id }) };
    const rq = (k: string) => new Request(`https://x.test/api/partner/v1/plans/${id}/extend`, { method: "POST", headers: { authorization: `Bearer ${k}`, "x-forwarded-for": ip() } });
    const balance = async () => Number((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${p.id}`)[0]!.n);
    const until = async () => String((await pg`select result_expires_at::text as t from trial_jobs where id = ${id}`)[0]!.t);
    const before = await until();
    const ra = await L.apiExt.POST(rq(k1), ctx);
    expect([ra.status, ((await ra.json()) as { error?: string }).error]).toEqual([403, "forbidden_perm"]);
    expect([await balance(), await until()]).toEqual([5, before]);   // агент: журнал и срок те же
    const rc = await L.apiExt.POST(rq(kc), ctx);
    const jc = (await rc.json()) as { remaining?: number; extendedDays?: number };
    expect([rc.status, jc.remaining, jc.extendedDays]).toEqual([200, 4, 365]);
    expect(await balance()).toBe(4);
    expect(await until()).not.toBe(before);
    // права — из одной таблицы lib/access/roles.ts: у бухгалтера и агента plans.extend нет, у ключа компании и администратора — есть
    const { can } = await import("@/lib/access/roles");
    const who = (role: "admin" | "accountant" | "agent" | "company_key") => ({ role, staffId: role === "company_key" ? null : 1, canTry: true, canApi: true });
    expect(["admin", "accountant", "agent", "company_key"].map((r) => can(who(r as "admin"), "plans.extend"))).toEqual([true, false, false, true]);
    // личный ключ бухгалтера не действует вовсе (ключ сотрудника — только агенту с API): 401, ничего не списано
    const [acc] = await pg`insert into partner_staff (partner_id, phone, role, name) values (${p.id}, ${"7914" + String(1000000 + ++n)}, 'accountant', 'Бух') returning id`;
    const kb = "pk_test_" + "b".repeat(40);
    await pg`insert into partner_keys (partner_id, key_hash, label, staff_id) values (${p.id}, ${L.papi.apiKeyHash(kb)}, 'бух', ${Number(acc!.id)})`;
    expect((await L.apiExt.POST(rq(kb), ctx)).status).toBe(401);
    expect(await balance()).toBe(4);
  });

  it("личный ключ агента: выпускает админ агенту с API; принимается, пока агент активен и с API; снять флаг / остановить — нет; вернуть — снова да", async () => {
    const p = await make();
    const noApi = await agent(p.id, true, false);
    expect(((await (await newKey(p.cookie, { label: "x", staffId: noApi })).json()) as { error: string }).error).toBe("bad_staff");
    const other = await make();
    const alien = await agent(other.id, false, true);
    expect((await newKey(p.cookie, { label: "x", staffId: alien })).status).toBe(400);
    expect((await newKey(p.cookie, { label: "x", staffId: "7" })).status).toBe(400);
    const ag = await agent(p.id, false, true);
    const r = await newKey(p.cookie, { label: "Пётр CRM", staffId: ag });
    const { key } = (await r.json()) as { key: string };
    expect(r.status).toBe(200);
    const company = (await (await newKey(p.cookie, { label: "сайт" })).json()) as { key: string };
    const byKey = await L.ak.apiKeyOwner(key);
    expect([byKey?.staffId, byKey?.keyId]).toEqual([ag, L.ak.apiKeyIdOf(key)]);
    expect((await L.ak.apiKeyOwner(company.key))?.staffId).toBeNull();
    const act = await L.actor.actorFromApiKey(apiReq(key));
    expect("actor" in act && [act.actor.role, act.actor.staffId, act.actor.canApi, act.actor.via]).toEqual(["agent", ag, true, "api_key"]);
    // Z177 n35: остаток — только ключу компании; агенту 403 forbidden_perm, ключ компании — 200 с числами
    const lim = await L.apiLimit.GET(apiReq(key));
    expect([lim.status, ((await lim.json()) as { error?: string }).error]).toEqual([403, "forbidden_perm"]);
    const limC = await L.apiLimit.GET(apiReq(company.key));
    expect(limC.status).toBe(200);
    expect(typeof ((await limC.json()) as { remaining?: unknown }).remaining).toBe("number");
    const actC = await L.actor.actorFromApiKey(apiReq(company.key));
    expect("actor" in actC && [actC.actor.role, actC.actor.staffId]).toEqual(["company_key", null]);
    const list = (await L.keys.lkKeys(p.id))!.keys;
    expect(list.find((k) => k.staffId === ag)?.staffName).toBe("Пётр");
    expect(list.filter((k) => k.staffId === null)).toHaveLength(1);

    await pg`update partner_staff set can_api = false where id = ${ag}`;
    expect(await L.ak.apiKeyOwner(key)).toBeNull();
    expect((await L.actor.actorFromApiKey(apiReq(key)) as { res?: Response }).res?.status).toBe(401);
    const ok = await pg`select count(*)::int as n from partner_keys k where k.partner_id = ${p.id} and k.active`;
    expect(ok[0]!.n).toBe(2);   // строки ключей не тронуты
    await pg`update partner_staff set can_api = true where id = ${ag}`;
    expect((await L.ak.apiKeyOwner(key))?.staffId).toBe(ag);
    expect((await post(L.one.POST, `https://x.test/api/lk/staff/${ag}`, p.cookie, ag, { active: false })).status).toBe(200);
    expect(await L.ak.apiKeyOwner(key)).toBeNull();
    expect((await L.actor.actorFromApiKey(apiReq(key)) as { res?: Response }).res?.status).toBe(401);
    expect((await L.ak.apiKeyOwner(company.key))?.staffId).toBeNull();

    const id = L.keys.keyId(L.papi.apiKeyHash(company.key));
    expect(await L.keys.revokeKey(p.id, id)).toBe(true);
    const ev = await pg`select action from admin_audit_log where partner_id = ${p.id} and action like 'api_key.%' order by id`;
    expect(ev.map((e) => e.action)).toEqual(["api_key.created", "api_key.created", "api_key.revoked"]);
    // Z130: каждая строка журнала — с «кто сделал». Выпуск через ручку — админ из сессии; отзыв без `by` — «кабинет».
    const who = await pg`select action, actor from admin_audit_log where partner_id = ${p.id} and action like 'api_key.%' order by id`;
    expect(who.map((e) => e.actor)).toEqual([`кабинет: сотрудник ${p.adminId}`, `кабинет: сотрудник ${p.adminId}`, "кабинет"]);
  });

  it("отзыв постоянного кода: код снят, входы до отзыва закрыты, новый вход — да; только админ своей компании; чужой — 404", async () => {
    const p = await make();
    const ag = await agent(p.id, true, false);
    await pg`update partner_staff set code_hash = ${"c".repeat(64)}, code_set_at = now() where id = ${ag}`;
    const old = tokenOf(ag, Date.now() - 60_000);
    expect(await L.auth.partnerOfRequest(new Request("https://x.test/", { headers: { cookie: old } }))).not.toBeNull();
    expect((await post(L.code.POST, `https://x.test/api/lk/staff/${ag}/code`, tokenOf(ag), ag)).status).toBe(403);
    const r = await post(L.code.POST, `https://x.test/api/lk/staff/${ag}/code`, p.cookie, ag);
    expect([r.status, await r.json()]).toEqual([200, { ok: true, had: true }]);
    const [row] = await pg`select code_hash, sessions_after from partner_staff where id = ${ag}`;
    expect([row!.code_hash, row!.sessions_after !== null]).toEqual([null, true]);
    expect(await L.auth.partnerOfRequest(new Request("https://x.test/", { headers: { cookie: old } }))).toBeNull();
    expect(await L.auth.partnerOfRequest(new Request("https://x.test/", { headers: { cookie: tokenOf(ag, Date.now() + 2000) } }))).not.toBeNull();
    expect(((await (await post(L.code.POST, `https://x.test/api/lk/staff/${ag}/code`, p.cookie, ag)).json()) as { had: boolean }).had).toBe(false);
    const other = await make();
    expect((await post(L.code.POST, `https://x.test/api/lk/staff/${other.adminId}/code`, p.cookie, other.adminId)).status).toBe(404);
    expect(await L.st.issuePermanentCodeFor(p.id, other.adminId)).toBeNull();
    const ev = await pg`select actor from admin_audit_log where partner_id = ${p.id} and action = 'perm_code.revoked'`;
    expect(ev.map((e) => e.actor)).toEqual([`кабинет: сотрудник ${p.adminId}`, `кабинет: сотрудник ${p.adminId}`]);
    await L.st.revokePermanentCode(p.id, ag, "owner");
    expect((await pg`select actor from admin_audit_log where partner_id = ${p.id} and action = 'perm_code.revoked' order by id desc limit 1`)[0]!.actor).toBe("админ");
    await L.co.markLogin(ag);
    expect((await pg`select actor from admin_audit_log where partner_id = ${p.id} and action = 'login.success'`).map((e) => e.actor)).toEqual([`кабинет: сотрудник ${ag}`]);
  });

  it("задания: агенту — только свои; админу и бухгалтеру — все компании; чужая компания — 404; бухгалтер не правит — 403", async () => {
    const p = await make();
    const other = await make();
    const ag = await agent(p.id, true, false), ag2 = await agent(p.id, true, false);
    const [acc] = await pg`insert into partner_staff (partner_id, phone, role) values (${p.id}, ${"7914" + String(1000000 + ++n)}, 'accountant') returning id`;
    await job("mine", p.id, ag);
    await job("his", p.id, ag2);
    await job("key", p.id, null);
    await job("alien", other.id, null);
    const who = async (staffId: number) => (await L.actor.actorFromRequest(new Request("https://x.test/", { headers: { cookie: tokenOf(staffId) } })))!;
    const seen = async (staffId: number) => {
      const a = await who(staffId);
      const { sql } = await import("drizzle-orm");
      const { rows } = await import("@/lib/trial/sql");
      return (await rows<{ id: string }>(sql`select id from trial_jobs where id like ${P + "%"} and ${L.jobs.jobScopeSql(a)} order by id`)).map((x) => x.id.slice(P.length));
    };
    expect(await seen(ag)).toEqual(["mine"]);
    expect(await seen(p.adminId)).toEqual(["his", "key", "mine"]);
    expect(await seen(Number(acc!.id))).toEqual(["his", "key", "mine"]);
    const A = await who(ag), ADM = await who(p.adminId), ACC = await who(Number(acc!.id));
    expect((await L.jobs.jobAccess(A, P + "mine", "edit")).ok).toBe(true);
    expect(await L.jobs.jobAccess(A, P + "his", "view")).toEqual({ ok: false, status: 403, error: "forbidden_perm" });
    expect(await L.jobs.jobAccess(A, P + "alien", "view")).toEqual({ ok: false, status: 404, error: "not_found" });
    expect(await L.jobs.jobAccess(A, P + "nothing", "view")).toEqual({ ok: false, status: 404, error: "not_found" });
    expect((await L.jobs.jobAccess(ADM, P + "his", "edit")).ok).toBe(true);
    expect((await L.jobs.jobAccess(ACC, P + "his", "view")).ok).toBe(true);
    expect(await L.jobs.jobAccess(ACC, P + "his", "edit")).toEqual({ ok: false, status: 403, error: "forbidden_perm" });
    const j = await L.jobs.jobAccess(ADM, P + "mine", "view");
    expect(j.ok && [j.job.createdBy, j.job.channel]).toEqual([ag, "lk"]);
  });

  it("решения №2: старые задания кабинета — legacy один раз; номер задания уникален в паре «компания, сотрудник» (два агента — два задания)", async () => {
    const p = await make();
    const sqlText = await fs.readFile(path.join(initDir, "095-partner-agent.sql"), "utf8");
    const ag1 = await agent(p.id, true, true), ag2 = await agent(p.id, true, true);
    const ins = (id: string, by: number | null, ref: string) => pg`insert into trial_jobs (id, status, partner_id, partner_ref, edit_key_hash, input_mime, input_bytes, created_by_staff_id)
      values (${P + id}, 'done', ${p.id}, ${ref}, ${"h".repeat(64)}, 'image/png', 1, ${by})`;
    await ins("a1", ag1, "crm-1");
    await ins("a2", ag2, "crm-1");
    await ins("c0", null, "crm-1");
    await expect(ins("a1b", ag1, "crm-1")).rejects.toThrow(/trial_jobs_partner_ref_uq/);
    await expect(ins("c0b", null, "crm-1")).rejects.toThrow(/trial_jobs_partner_ref_uq/);
    // повторный прогон 067 (старое имя индекса) и 095 не падает на «дублях» двух агентов и legacy новым не ставит
    await ins("lk-new", null, "lk-999");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      await tx.unsafe(await fs.readFile(path.join(initDir, "067-partner-api.sql"), "utf8"));
      await tx.unsafe(sqlText);
    });
    const [l] = await pg`select legacy from trial_jobs where id = ${P + "lk-new"}`;
    expect(l!.legacy).toBe(false);
    const [ix] = await pg`select indexdef from pg_indexes where indexname = 'trial_jobs_partner_ref_uq'`;
    expect(ix!.indexdef).toContain("created_by_staff_id");
  });

  it("Р2 по ключу API: остановленная компания — чтение 200 (лимит, планировка), изменение 403 company_stopped (приём, продление, проба связи); без ключа и чужой ключ — 401", async () => {
    const p = await make();
    const key = (await (await newKey(p.cookie, { label: "сайт" })).json() as { key: string }).key;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${p.id}, 'paid', 5)`;
    const tail = "api1".padEnd(18, "x");   // номер задания — 22 знака, как у настоящих (validId)
    await job(tail, p.id, null);
    const id = P + tail;
    const rq = (m: string, u: string, k: string | null, body?: BodyInit) => new Request(`https://x.test/api/partner/v1${u}`, { method: m, body,
      headers: { ...(k ? { authorization: `Bearer ${k}` } : {}), "x-forwarded-for": ip(), ...(typeof body === "string" ? { "content-type": "application/json" } : {}) } });
    const codeOf = async (r: Response) => [r.status, ((await r.json()) as { error?: string }).error ?? "ok"];
    const ctx = { params: Promise.resolve({ id }) };
    expect((await L.apiLimit.GET(rq("GET", "/limit", key))).status).toBe(200);
    await pg`update partners set stopped = true where id = ${p.id}`;
    expect((await L.apiLimit.GET(rq("GET", "/limit", key))).status).toBe(200);
    expect((await L.apiPlan.GET(rq("GET", `/plans/${id}`, key), ctx)).status).toBe(200);
    const fd = new FormData();
    fd.append("externalRef", "flat-1");
    fd.append("file", new Blob([new Uint8Array(64)]), "plan.png");
    expect(await codeOf(await L.apiPlans.POST(rq("POST", "/plans", key, fd)))).toEqual([403, "company_stopped"]);
    expect(await codeOf(await L.apiExt.POST(rq("POST", `/plans/${id}/extend`, key, JSON.stringify({ expiresAt: new Date().toISOString() })), ctx))).toEqual([403, "company_stopped"]);
    expect(await codeOf(await L.apiPing.POST(rq("POST", "/ping", key)))).toEqual([403, "company_stopped"]);
    expect((await pg`select count(*)::int as n from trial_jobs where partner_id = ${p.id}`)[0]!.n).toBe(1);   // ничего не принято
    expect(await codeOf(await L.apiLimit.GET(rq("GET", "/limit", null)))).toEqual([401, "unauthorized"]);
    expect(await codeOf(await L.apiPlans.POST(rq("POST", "/plans", "rl_test_" + "x".repeat(40), fd)))).toEqual([401, "unauthorized"]);
    await pg`update partners set stopped = false where id = ${p.id}`;
    expect((await L.apiPing.POST(rq("POST", "/ping", key))).status).not.toBe(403);   // сняли остановку — проба связи снова доходит до дела
  });

  it("Р1: сотрудника удалили — задание остаётся, автор пуст (on delete set null), и на базе, где 095 стояла со старой связью", async () => {
    const fk = async () => (await pg`select con.confdeltype as d from pg_constraint con join pg_attribute att on att.attrelid = con.conrelid and att.attnum = any (con.conkey)
      where con.conrelid = 'trial_jobs'::regclass and con.contype = 'f' and att.attname = 'created_by_staff_id'`).map((r) => r.d);
    const sqlText = await fs.readFile(path.join(initDir, "095-partner-agent.sql"), "utf8");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      const [c] = await tx`select con.conname from pg_constraint con join pg_attribute att on att.attrelid = con.conrelid and att.attnum = any (con.conkey)
        where con.conrelid = 'trial_jobs'::regclass and con.contype = 'f' and att.attname = 'created_by_staff_id'`;
      await tx.unsafe(`alter table trial_jobs drop constraint "${c!.conname}"`);
      await tx`alter table trial_jobs add constraint trial_jobs_created_by_staff_id_fkey foreign key (created_by_staff_id) references partner_staff (id)`;   // как в первой 095
      await tx.unsafe(sqlText);
      await tx.unsafe(sqlText);
    });
    expect(await fk()).toEqual(["n"]);   // одна связь, set null
    const p = await make();
    const ag = await agent(p.id, true, false);
    await job("gone", p.id, ag);
    await pg`delete from partner_staff where id = ${ag}`;
    const [j] = await pg`select partner_id, created_by_staff_id from trial_jobs where id = ${P + "gone"}`;
    expect([j!.partner_id, j!.created_by_staff_id]).toEqual([p.id, null]);
  });

  it("решения №2: остановленная компания — только чтение; остановленный сотрудник — ничего; правка по ссылке проверяется каждый раз", async () => {
    const p = await make();
    const ag = await agent(p.id, true, false);
    await job("own", p.id, ag);
    await job("co", p.id, null);
    await pg`insert into trial_jobs (id, status, partner_id, partner_ref, edit_key_hash, input_mime, input_bytes, legacy)
      values (${P + "old"}, 'done', ${p.id}, 'lk-1', ${"h".repeat(64)}, 'image/png', 1, true)`;
    await job("pub", null, null);
    expect(await L.jobs.linkEditAllowed(P + "own")).toEqual({ ok: true });
    expect(await L.jobs.linkEditAllowed(P + "co")).toEqual({ ok: true });
    expect(await L.jobs.linkEditAllowed(P + "old")).toEqual({ ok: false, reason: "legacy" });
    expect(await L.jobs.linkEditAllowed(P + "pub")).toEqual({ ok: true });
    expect((await L.jobs.linkEditAllowed(P + "nothing")).ok).toBe(false);
    const adm = (await L.actor.actorFromRequest(new Request("https://x.test/", { headers: { cookie: p.cookie } })))!;
    expect((await L.jobs.jobAccess(adm, P + "old", "edit")).ok).toBe(true);   // старое — правит админ из сессии кабинета

    await pg`update partner_staff set active = false where id = ${ag}`;
    expect(await L.jobs.linkEditAllowed(P + "own")).toEqual({ ok: false, reason: "author_off" });
    expect(await L.actor.actorFromRequest(new Request("https://x.test/", { headers: { cookie: tokenOf(ag) } }))).toBeNull();
    await pg`update partner_staff set active = true where id = ${ag}`;

    await pg`update partners set stopped = true where id = ${p.id}`;
    expect(await L.jobs.linkEditAllowed(P + "own")).toEqual({ ok: false, reason: "company_stopped" });
    expect(await L.jobs.linkEditAllowed(P + "co")).toEqual({ ok: false, reason: "company_stopped" });
    expect(await L.auth.partnerOfRequest(new Request("https://x.test/", { headers: { cookie: p.cookie } }))).toBeNull();   // старые ручки — как раньше
    const ro = (await L.actor.actorFromRequest(new Request("https://x.test/", { headers: { cookie: p.cookie } })))!;
    expect(ro.readOnly).toBe(true);
    expect((await L.jobs.jobAccess(ro, P + "own", "view")).ok).toBe(true);
    expect(await L.jobs.jobAccess(ro, P + "own", "edit")).toEqual({ ok: false, status: 403, error: "company_stopped" });
    const me = (await (await L.me.GET(new Request("https://x.test/api/lk/me", { headers: { cookie: p.cookie } }))).json()) as { readOnly: boolean; perms: string[] };
    expect([me.readOnly, me.perms.sort()]).toEqual([true, ["docs.view", "finance.view", "plans.view.all", "plans.view.own"]]);
    expect((ro.partner as { keyHash?: unknown }).keyHash).toBeNull();   // из кабинета ключа нет (поле ApiPartner с ветки a3)
    // Р2: изменение остановленной компании — 403 company_stopped (ворота gate и requirePerm), чтение — 200, без сессии — 401.
    const stoppedErr = async (r: Response) => [r.status, ((await r.json()) as { error?: string }).error];
    expect(await stoppedErr(await addSt(p.cookie, { phone: "+7 913 000-00-77", role: "agent" }))).toEqual([403, "company_stopped"]);
    expect(await stoppedErr(await newKey(p.cookie, { label: "x" }))).toEqual([403, "company_stopped"]);
    expect(await stoppedErr(await post(L.code.POST, `https://x.test/api/lk/staff/${ag}/code`, p.cookie, ag))).toEqual([403, "company_stopped"]);
    expect((await L.keysR.GET(new Request("https://x.test/api/lk/keys", { headers: hdr(p.cookie) }))).status).toBe(200);   // Р2: чтение — 200 (право роли admin)
    const agCookie = tokenOf(ag);
    expect(await stoppedErr(await L.keysR.GET(new Request("https://x.test/api/lk/keys", { headers: hdr(agCookie) })))).toEqual([403, "forbidden_perm"]);   // агенту ключей компании нет и так
    expect((await L.me.GET(new Request("https://x.test/api/lk/me", { headers: { cookie: p.cookie } }))).status).toBe(200);
    expect(await stoppedErr(await addSt("", { phone: "+7 913 000-00-78", role: "agent" }))).toEqual([401, "unauthorized"]);
    expect((await pg`select count(*)::int as n from partner_staff where partner_id = ${p.id}`)[0]!.n).toBe(2);   // ничего не добавилось
    await pg`update partners set stopped = false where id = ${p.id}`;
    expect((await addSt(p.cookie, { phone: "+7 913 000-00-79", role: "agent" })).status).toBe(201);   // сняли остановку — снова можно
  });
});
