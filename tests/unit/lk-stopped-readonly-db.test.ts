import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { vectorFixture } from "./_partner-vector-fixture";

// Z134 (❓2 владельца): остановленный партнёр в кабинете только ЧИТАЕТ — входит, видит список, смотрит и скачивает готовый чертёж до конца срока
// (и отчёт для акта); всё остальное (пакет, ключи, сотрудники, продление, снятие, правка номера) закрыто. На НАСТОЯЩЕЙ Postgres, только при TEST_DATABASE_URL.
// Р2 (директор, 28.12, сборка c2): одно правило на весь кабинет — чтение остановленной компании 200, любое изменение 403 `company_stopped`, 401 — только без сессии.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkro-";

// Страницы кабинета читают cookie и перенаправляют через next/*: подменяем их, чтобы проверить решение страницы (куда отправили).
let jar: string | undefined;
vi.mock("next/headers", () => ({ cookies: async () => ({ get: (name: string) => (jar && jar.startsWith(`${name}=`) ? { name, value: jar.slice(name.length + 1) } : undefined) }) }));
vi.mock("next/navigation", () => ({ redirect: (to: string) => { throw new Error(`REDIRECT:${to}`); } }));

type Lib = {
  list: typeof import("@/app/api/lk/plans/route");
  one: typeof import("@/app/api/lk/plans/[id]/route");
  vec: typeof import("@/app/api/lk/plans/[id]/vector/route");
  ext: typeof import("@/app/api/lk/plans/[id]/extend/route");
  limit: typeof import("@/app/api/lk/limit/route");
  keys: typeof import("@/app/api/lk/keys/route");
  company: typeof import("@/app/api/lk/company/route");
  otchet: typeof import("@/app/api/lk/otchet/route");
  istoriya: typeof import("@/app/api/lk/istoriya/route");
  session: typeof import("@/app/api/lk/session/route");
  podpiska: typeof import("@/app/api/lk/podpiska/route");
  topup: typeof import("@/app/api/lk/limit/request/route");
  staff: typeof import("@/app/api/lk/staff/route");
  webhook: typeof import("@/app/api/lk/webhook/route");
  lk: typeof import("@/lib/lk/session");
  code: typeof import("@/lib/lk/login-code");
  auth: typeof import("@/lib/lk/auth");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `203.0.113.${1 + Math.floor(Math.random() * 250)}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const h = (cookie: string | null) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}) });
const vec = (cookie: string | null, id: string, qs = "") => L.vec.GET(new Request(`https://x.test/api/lk/plans/${id}/vector${qs}`, { headers: h(cookie) }), ctx(id));

type Who = { id: string; staffId: number; phone: string; cookie: string };
async function make(name: string, o: { stopped?: boolean } = {}): Promise<Who> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  const phone = `7901${String(Math.floor(Math.random() * 1e7)).padStart(7, "0")}`;
  await pg`insert into partners (id, name, mode, phone, stopped) values (${id}, ${name}, 'live', ${phone}, ${o.stopped ?? false})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'paid', 10)`;
  const [s] = await pg`insert into partner_staff (partner_id, phone, role) values (${id}, ${phone}, 'admin') returning id`;
  const staffId = Number(s!.id);
  return { id, staffId, phone, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(staffId, Date.now())!}` };
}
async function job(partner: string, o: { status?: string; until?: number; revoked?: boolean; withResult?: boolean } = {}): Promise<string> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  const done = (o.status ?? "done") === "done" && !o.revoked;
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, result, result_version, result_expires_at, partner_revoked_at)
    values (${id}, ${o.status ?? "done"}, 'image/png', 10, ${partner}, ${`ref-${n}`}, ${done && o.withResult !== false ? pg.json(vectorFixture() as never) : null}, 1,
      ${pg`now() + ${(o.until ?? 30) * 24 * 60 + " minutes"}::interval`}, ${o.revoked ? pg`now()` : null})`;
  return id;
}
const stop = (id: string, v = true) => pg`update partners set stopped = ${v} where id = ${id}`;

describe.skipIf(!URL)("остановленный партнёр в кабинете: только чтение готового (real postgres)", () => {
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
    L = {
      list: await import("@/app/api/lk/plans/route"),
      one: await import("@/app/api/lk/plans/[id]/route"),
      vec: await import("@/app/api/lk/plans/[id]/vector/route"),
      ext: await import("@/app/api/lk/plans/[id]/extend/route"),
      limit: await import("@/app/api/lk/limit/route"),
      keys: await import("@/app/api/lk/keys/route"),
      company: await import("@/app/api/lk/company/route"),
      otchet: await import("@/app/api/lk/otchet/route"),
      istoriya: await import("@/app/api/lk/istoriya/route"),
      session: await import("@/app/api/lk/session/route"),
      podpiska: await import("@/app/api/lk/podpiska/route"),
      topup: await import("@/app/api/lk/limit/request/route"),
      staff: await import("@/app/api/lk/staff/route"),
      webhook: await import("@/app/api/lk/webhook/route"),
      lk: await import("@/lib/lk/session"),
      code: await import("@/lib/lk/login-code"),
      auth: await import("@/lib/lk/auth"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from lk_login_links where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    jar = undefined;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("вход: остановленный партнёр находится по телефону (код придёт), выключенный сотрудник — нет", async () => {
    const a = await make("Стоп", { stopped: true });
    expect(await L.code.staffByPhone(a.phone)).toEqual({ id: a.staffId, partnerId: a.id });
    await pg`update partner_staff set active = false where id = ${a.staffId}`;
    expect(await L.code.staffByPhone(a.phone)).toBeNull();
  });

  it("список заданий: остановленному читается (readOnly, чертёж можно, снять/продлить нельзя, «пакет закончился» не показывается); действующему — как было", async () => {
    const a = await make("Стоп", { stopped: true });
    const act = await make("Живой");
    await pg`delete from partner_limit_ledger where partner_id = ${a.id}`;       // пакет «закончился»: у действующего была бы красная полоса
    const done = await job(a.id);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'paid', 1, null), (${a.id}, 'reserve', -1, ${done})`;
    const expired = await job(a.id, { until: -1 });
    await job(act.id);
    const r = await L.list.GET(new Request("https://x.test/api/lk/plans", { headers: h(a.cookie) }));
    expect(r.status).toBe(200);
    const v = (await r.json()) as { items: { id: string; status: string; canRevoke: boolean; canExtend: boolean; canVector: boolean }[]; readOnly: boolean; exhausted: boolean };
    expect(v.readOnly).toBe(true);
    expect(v.exhausted).toBe(false);
    const by = Object.fromEntries(v.items.map((x) => [x.id, x]));
    expect(by[done]).toMatchObject({ status: "done", canRevoke: false, canExtend: false, canVector: true });
    expect(by[expired]).toMatchObject({ status: "expired", canVector: false });
    expect(v.items.length).toBe(2);                                           // чужое задание не видно
    const live = (await (await L.list.GET(new Request("https://x.test/api/lk/plans", { headers: h(act.cookie) }))).json()) as { readOnly: boolean; items: { canRevoke: boolean; canExtend: boolean }[] };
    expect(live.readOnly).toBe(false);
    expect(live.items[0]).toMatchObject({ canRevoke: true, canExtend: true });
  });

  it("чертёж: остановленный смотрит (SVG в окне) и скачивает (SVG и JSON файлом); чужое — 404; не готово, снято, срок вышел — 409; без входа — 401; плохой формат — 400", async () => {
    const a = await make("Стоп", { stopped: true });
    const b = await make("Другой");
    const ok = await job(a.id);
    const r = await vec(a.cookie, ok);
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toContain("image/svg+xml");
    expect(r.headers.get("content-disposition")).toMatch(/^inline;/);
    expect(await r.text()).toContain("<svg");
    const dl = await vec(a.cookie, ok, "?download=1");
    expect(dl.headers.get("content-disposition")).toMatch(/^attachment; filename="plan-.*\.svg"$/);
    const js = await vec(a.cookie, ok, "?format=json&download=1");
    expect(js.status).toBe(200);
    expect(js.headers.get("content-disposition")).toMatch(/^attachment; filename="plan-.*\.json"$/);
    expect(((await js.json()) as { units: string }).units).toBe("mm");
    expect((await vec(a.cookie, await job(b.id))).status).toBe(404);          // чужое
    expect((await vec(a.cookie, await job(a.id, { status: "running" }))).status).toBe(409);
    expect((await vec(a.cookie, await job(a.id, { revoked: true }))).status).toBe(409);
    expect((await vec(a.cookie, await job(a.id, { until: -1 }))).status).toBe(409);      // срок вышел, уборка ещё не пришла
    expect((await vec(null, ok)).status).toBe(401);
    expect((await vec(a.cookie, ok, "?format=pdf")).status).toBe(400);
    expect((await vec(a.cookie, "../x")).status).toBe(404);
  });

  it("Р2: чтение остановленной — 200 (лимит, ключи, компания, история, подписка, сессия, отчёт); любое изменение — 403 company_stopped, ничего не меняется; без сессии — 401", async () => {
    const a = await make("Стоп", { stopped: true });
    const id = await job(a.id);
    const get = (f: (r: Request) => Promise<Response>, u: string, cookie: string | null = a.cookie) => f(new Request(`https://x.test${u}`, { headers: h(cookie) }));
    for (const [f, u] of [[L.limit.GET, "/api/lk/limit"], [L.keys.GET, "/api/lk/keys"], [L.company.GET, "/api/lk/company"], [L.istoriya.GET, "/api/lk/istoriya"],
      [L.podpiska.GET, "/api/lk/podpiska"], [L.session.GET, "/api/lk/session"], [L.otchet.GET, "/api/lk/otchet"], [L.list.GET, "/api/lk/plans"]] as const) {
      expect([u, (await get(f, u)).status]).toEqual([u, 200]);
      expect([u, (await get(f, u, null)).status]).toEqual([u, 401]);
    }
    const stoppedOf = async (r: Response) => [r.status, ((await r.json()) as { error?: string }).error];
    const body = (m: string, u: string, b: unknown, cookie: string | null = a.cookie) => new Request(`https://x.test${u}`, { method: m, headers: h(cookie), body: JSON.stringify(b) });
    const send = (m: "PATCH" | "DELETE", b?: unknown) => L.one[m](new Request(`https://x.test/api/lk/plans/${id}`, { method: m, headers: h(a.cookie), ...(b === undefined ? {} : { body: JSON.stringify(b) }) }), ctx(id));
    const changes: Array<[string, Promise<Response>]> = [
      ["правка номера", send("PATCH", { label: "x" })],
      ["снятие", send("DELETE")],
      ["продление", L.ext.POST(body("POST", `/api/lk/plans/${id}/extend`, { expiresAt: new Date().toISOString() }), ctx(id))],
      ["загрузка", L.list.POST(new Request("https://x.test/api/lk/plans", { method: "POST", headers: { cookie: a.cookie, "x-forwarded-for": ip() }, body: new FormData() }))],
      ["счёт на пакет", L.topup.POST(body("POST", "/api/lk/limit/request", { qty: 10, name: "ООО Ромашка", inn: "7707083893" }))],
      ["подписка: заявка", L.podpiska.POST(body("POST", "/api/lk/podpiska", { qty: 10, day: 5 }))],
      ["подписка: правка", L.podpiska.PATCH(body("PATCH", "/api/lk/podpiska", { lowMail: false }))],
      ["сотрудник", L.staff.POST(body("POST", "/api/lk/staff", { phone: "+7 913 000-00-55", role: "admin" }))],
      ["ключ", L.keys.POST(body("POST", "/api/lk/keys", { label: "x" }))],
      ["адрес сообщений", L.webhook.PUT(body("PUT", "/api/lk/webhook", { url: "https://example.com/hook" }))],
      ["реквизиты", L.company.POST(body("POST", "/api/lk/company", { name: "Новое имя" }))],
    ];
    for (const [what, r] of changes) expect([what, ...(await stoppedOf(await r))]).toEqual([what, 403, "company_stopped"]);
    expect(Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${a.id} and kind = 'extend'`)[0]!.n)).toBe(0);
    expect((await pg`select partner_label, partner_revoked_at from trial_jobs where id = ${id}`)[0]).toMatchObject({ partner_label: null, partner_revoked_at: null });
    expect(Number((await pg`select count(*)::int as n from partner_staff where partner_id = ${a.id}`)[0]!.n)).toBe(1);
    expect(Number((await pg`select count(*)::int as n from trial_jobs where partner_id = ${a.id}`)[0]!.n)).toBe(1);
    expect(await stoppedOf(await L.one.PATCH(body("PATCH", `/api/lk/plans/${id}`, { label: "x" }, null), ctx(id)))).toEqual([401, "unauthorized"]);   // без сессии — 401
    await stop(a.id, false);                                                   // сняли остановку — то же самое открывается
    expect((await send("PATCH", { label: "x" })).status).toBe(200);
  });

  it("страницы: «Лимит», «Ключи», «Сотрудники» отправляют остановленного на «Задания»; действующего пускают; без входа — на вход; индекс и «вход» ведут вошедшего дальше", async () => {
    const a = await make("Стоп", { stopped: true });
    const act = await make("Живой");
    jar = a.cookie;
    await expect(L.auth.requireActivePartner()).rejects.toThrow("REDIRECT:/lk/zadaniya");
    expect((await L.auth.requirePartner(true)).stopped).toBe(true);           // каркас кабинета остановленного пускает (только чтение)
    expect(await L.auth.partnerSession()).toBeNull();                          // обычные страницы его не видят
    expect((await L.auth.partnerSession(true))?.id).toBe(a.id);
    jar = act.cookie;
    expect((await L.auth.requireActivePartner()).id).toBe(act.id);
    expect(L.auth.lkHome({ stopped: true })).toBe("/lk/zadaniya");
    expect(L.auth.lkHome({ stopped: false })).toBe("/lk/limit");
    jar = undefined;
    await expect(L.auth.requireActivePartner()).rejects.toThrow(/REDIRECT:\/lk\/vhod/);
  });
});
