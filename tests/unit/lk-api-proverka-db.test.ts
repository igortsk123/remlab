import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { validPng as png } from "./_trial-helpers";

// Z177-n43: «Проверка подключения» кабинета на НАСТОЯЩЕЙ Postgres. Выключатель, права (админ — да; бухгалтер, агент — 403; без входа — 401; владелец — от имени
// выбранной компании), «Остаток» = остаток по ledger, «Загрузить» — ровно один резерв −1, повтор того же файла и номера — без второго списания,
// ключа нет ни в одном ответе, служебных ключей ≤ 1 (и после «рестарта» — сброса памяти), чужая компания не видна, предел ключей не съеден.
// Только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `lk-api-proverka-db-${process.pid}`);
const OWN = "o".repeat(40);
const P = "lkpv-";

type Lib = {
  lim: typeof import("@/app/api/lk/api-proverka/limit/route");
  plans: typeof import("@/app/api/lk/api-proverka/plans/route");
  status: typeof import("@/app/api/lk/api-proverka/status/route");
  pv: typeof import("@/lib/lk/api-proverka");
  lk: typeof import("@/lib/lk/session");
  adm: typeof import("@/lib/admin/session");
  limit: typeof import("@/lib/partner-api/limit");
  keys: typeof import("@/lib/lk/keys");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let ipN = 0;
const seen: string[] = [];                                                       // все тексты ответов — проверить, что ключа нет нигде

const hdr = (cookie: string | null): Record<string, string> => ({ "x-forwarded-for": `10.43.${Math.floor(++ipN / 200)}.${ipN % 200}`, ...(cookie ? { cookie } : {}) });
const q = (p?: string, extra = "") => `${p ? `p=${p}` : ""}${extra}`;
async function take(r: Response): Promise<{ status: number; body: Record<string, unknown> }> {
  const t = await r.text();
  seen.push(t);
  return { status: r.status, body: (t ? JSON.parse(t) : {}) as Record<string, unknown> };
}
const limit = (cookie: string | null, p?: string) => L.lim.GET(new Request(`https://x.test/api/lk/api-proverka/limit?${q(p)}`, { headers: hdr(cookie) })).then(take);
const status = (cookie: string | null, id: string, p?: string) => L.status.GET(new Request(`https://x.test/api/lk/api-proverka/status?${q(p, `&id=${id}`)}`, { headers: hdr(cookie) })).then(take);
function upload(cookie: string | null, ref: string, bytes = png(2048), p?: string) {
  const fd = new FormData();
  fd.append("externalRef", ref);
  fd.append("file", new Blob([new Uint8Array(bytes)]), "plan.png");
  return L.plans.POST(new Request(`https://x.test/api/lk/api-proverka/plans?${q(p)}`, { method: "POST", body: fd, headers: hdr(cookie) })).then(take);
}

async function company(test = 10): Promise<{ id: string; admin: string; accountant: string; agent: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email) values (${id}, ${`Компания ${id}`}, 'test', ${`${id}@lkpv-test.example`})`;
  const cookie = async (role: string, extra = {}) => {
    const flags = { can_try: false, can_api: false, ...extra };
    const [s] = await pg`insert into partner_staff (partner_id, email, role, can_try, can_api) values (${id}, ${`${role}.${id}@lkpv-test.example`}, ${role}, ${flags.can_try}, ${flags.can_api}) returning id`;
    return `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}`;
  };
  if (test > 0) await L.limit.topup(id, "test", test);
  return { id, admin: await cookie("admin"), accountant: await cookie("accountant"), agent: await cookie("agent", { can_try: true, can_api: true }) };
}
const reserves = async (pid: string) => (await pg`select count(*)::int as n, coalesce(sum(qty), 0)::int as s from partner_limit_ledger where partner_id = ${pid} and kind = 'reserve'`)[0] as { n: number; s: number };
const svc = async (pid: string) => (await pg`select count(*) filter (where active)::int as live, count(*)::int as all from partner_keys where partner_id = ${pid} and 'proverka' = any(scopes)`)[0] as { live: number; all: number };

describe.skipIf(!URL)("Z177-n43: «Проверка подключения» кабинета (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_OWN_KEY = OWN;
    process.env.PARTNER_API = "1";
    process.env.LK_API_PROVERKA = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      lim: await import("@/app/api/lk/api-proverka/limit/route"),
      plans: await import("@/app/api/lk/api-proverka/plans/route"),
      status: await import("@/app/api/lk/api-proverka/status/route"),
      pv: await import("@/lib/lk/api-proverka"),
      lk: await import("@/lib/lk/session"),
      adm: await import("@/lib/admin/session"),
      limit: await import("@/lib/partner-api/limit"),
      keys: await import("@/lib/lk/keys"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from rate_limits where key like 'lk-api-proverka:%' or key like 'partner-api%'`;
  };
  beforeEach(async () => { process.env.LK_API_PROVERKA = "1"; L.pv.forgetProverkaKeys(); await clean(); });
  afterAll(async () => {
    if (dbLock) await clean();
    delete process.env.LK_API_PROVERKA;
    delete process.env.PARTNER_API;
    delete process.env.TRIAL_DIR;
    await fs.rm(DIR, { recursive: true, force: true });
    await pg?.end();
    await dbLock?.release();
  });

  it("выключатель не задан — 404 всех ручек даже администратору; ключ не выпущен", async () => {
    const a = await company();
    delete process.env.LK_API_PROVERKA;
    expect((await limit(a.admin)).status).toBe(404);
    expect((await upload(a.admin, "r-off")).status).toBe(404);
    expect((await status(a.admin, "abc")).status).toBe(404);
    expect(await svc(a.id)).toEqual({ live: 0, all: 0 });
    expect((await reserves(a.id)).n).toBe(0);
  });

  it("права: администратор — 200; бухгалтер и агент — 403; без входа — 401", async () => {
    const a = await company();
    expect((await limit(a.admin)).status).toBe(200);
    for (const c of [a.accountant, a.agent]) {
      expect((await limit(c)).status).toBe(403);
      expect((await upload(c, "r-x")).status).toBe(403);
      expect((await status(c, "abc")).status).toBe(403);
    }
    expect((await limit(null)).status).toBe(401);
    expect((await upload(null, "r-y")).status).toBe(401);
    expect((await reserves(a.id)).n).toBe(0);
  });

  it("«Остаток» = остаток по ledger; «Загрузить» — ровно один резерв −1; повтор того же файла и номера — без второго списания", async () => {
    const a = await company(10);
    const l0 = await limit(a.admin);
    expect(l0.body).toMatchObject({ mode: "test", remaining: 10, total: 10 });
    expect(l0.body.remaining).toBe((await L.limit.limitView(a.id))!.remaining);
    const bytes = png(3000);
    const u1 = await upload(a.admin, "proverka-1", bytes);
    expect(u1.status).toBe(201);
    expect(u1.body).toMatchObject({ externalRef: "proverka-1", status: "queued", remaining: 9 });
    expect(await reserves(a.id)).toEqual({ n: 1, s: -1 });
    const u2 = await upload(a.admin, "proverka-1", bytes);                          // двойной клик / повтор
    expect(u2.status).toBe(200);
    expect(u2.body.id).toBe(u1.body.id);
    expect(await reserves(a.id)).toEqual({ n: 1, s: -1 });
    expect((await limit(a.admin)).body.remaining).toBe(9);
    const u3 = await upload(a.admin, "proverka-1", png(4000));                      // тот же номер, другой файл — 422 и фраза API
    expect(u3.status).toBe(422);
    expect(u3.body.error).toBe("ref_conflict");
    expect(typeof u3.body.message).toBe("string");
    expect(await reserves(a.id)).toEqual({ n: 1, s: -1 });
    const st = await status(a.admin, String(u1.body.id));
    expect(st.status).toBe(200);
    expect(st.body).toMatchObject({ id: u1.body.id, externalRef: "proverka-1", status: "queued", tourUrl: null });
  });

  it("служебный ключ: ≤ 1 живой после трёх обращений и после «рестарта» (память сброшена); предел ключей компании не съеден", async () => {
    const a = await company();
    await limit(a.admin); await limit(a.admin); await limit(a.admin);
    expect(await svc(a.id)).toEqual({ live: 1, all: 1 });
    L.pv.forgetProverkaKeys();                                                     // рестарт сервера
    expect((await limit(a.admin)).status).toBe(200);
    expect(await svc(a.id)).toEqual({ live: 1, all: 2 });                           // прежний отозван, новый один
    const [k] = await pg`select label, staff_id from partner_keys where partner_id = ${a.id} and active and 'proverka' = any(scopes)`;
    expect(k).toMatchObject({ label: L.pv.PROVERKA_KEY_LABEL, staff_id: null });
    await pg`update partners set api_keys_max = 1 where id = ${a.id}`;
    const own = await L.keys.createKey(a.id, "Сайт", null, null);                  // служебный ключ в пределе не считается
    expect(own.ok).toBe(true);
    expect((await L.keys.createKey(a.id, "Сайт 2", null, null)).ok).toBe(false);
    const list = (await L.keys.lkKeys(a.id))!.keys;                               // Z177-n47 ч.3: служебный — по праву proverka (окно отзыва говорит иначе)
    expect(list.filter((k) => k.active).map((k) => [k.label, k.service])).toEqual(expect.arrayContaining([[L.pv.PROVERKA_KEY_LABEL, true], ["Сайт", false]]));
    await pg`update partner_keys set active = false where partner_id = ${a.id} and 'proverka' = any(scopes)`;   // отозвали руками в «Подключение сайта»
    expect((await limit(a.admin)).status).toBe(200);                                // выпущен новый, запрос прошёл
    expect((await svc(a.id)).live).toBe(1);
  });

  it("чужая компания не видна: администратор с ?p=чужой — своя компания; чужое задание — 404", async () => {
    const a = await company(10);
    const b = await company(5);
    expect((await limit(a.admin, b.id)).body.remaining).toBe(10);                   // ?p= сотруднику не действует
    const ub = await upload(b.admin, "b-1");
    expect(ub.status).toBe(201);
    const st = await status(a.admin, String(ub.body.id), b.id);
    expect(st.status).toBe(404);
    expect((await reserves(a.id)).n).toBe(0);
    expect(await svc(a.id)).toEqual({ live: 1, all: 1 });
  });

  it("владелец (вход «Админ»): от имени выбранной компании; без выбора или несуществующая — 400", async () => {
    const tok = L.adm.signAdminToken(Date.now());
    expect(tok).not.toBeNull();
    const own = `${L.adm.ADMIN_COOKIE}=${tok}`;
    const a = await company(7);
    expect((await limit(own, a.id)).body).toMatchObject({ remaining: 7 });
    expect((await limit(own)).status).toBe(400);
    expect((await limit(own, `${P}net`)).status).toBe(400);
    const u = await upload(own, "own-1", png(2500), a.id);
    expect(u.status).toBe(201);
    expect(await reserves(a.id)).toEqual({ n: 1, s: -1 });
  });

  it("ключа нет ни в одном ответе ручек", () => {
    expect(seen.length).toBeGreaterThan(20);
    for (const t of seen) expect(t).not.toMatch(/rl_(test|live)_/);
  });
});
