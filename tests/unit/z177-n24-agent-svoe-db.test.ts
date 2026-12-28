// Z177 (находка d1 в проходе n24): «Задания» — агент видит и правит ТОЛЬКО свои задания; «Ваш номер» и «Снять публикацию» — по праву роли, а не только по компании.
// До правки: список агента показывал все задания компании; PATCH/DELETE работали у бухгалтера и агента (кнопки только скрывались); чертёж чужого задания агенту открывался.
import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

const URL_DB = process.env.TEST_DATABASE_URL;
const P = "lkag-";

type Lib = {
  list: typeof import("@/app/api/lk/plans/route");
  one: typeof import("@/app/api/lk/plans/[id]/route");
  vec: typeof import("@/app/api/lk/plans/[id]/vector/route");
  lk: typeof import("@/lib/lk/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let ipSeq = 0;
const ip = () => `198.52.${1 + Math.floor(ipSeq / 250) % 250}.${1 + (ipSeq++ % 250)}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });

type Co = { id: string; admin: string; accountant: string; agentA: string; agentB: string; staffA: number; staffB: number };
async function company(stopped = false): Promise<Co> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, stopped) values (${id}, 'Роли', 'live', ${`${id}@lkag-test.example`}, ${stopped})`;
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, 'paid', 10, 130)`;
  const staff = async (role: string, tag: string, extra = false) => {
    const [s] = await pg`insert into partner_staff (partner_id, email, role, can_try, can_api) values (${id}, ${`${tag}-${id}@lkag-test.example`}, ${role}, ${extra}, false) returning id`;
    return { sid: Number(s!.id), cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
  };
  const a = await staff("admin", "adm");
  const b = await staff("accountant", "acc");
  const c = await staff("agent", "ga", true);
  const d = await staff("agent", "gb", true);
  return { id, admin: a.cookie, accountant: b.cookie, agentA: c.cookie, agentB: d.cookie, staffA: c.sid, staffB: d.sid };
}
async function job(partner: string, staff: number | null, status = "done"): Promise<string> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, source_channel, created_by_staff_id, created_at, result_expires_at, expires_at)
    values (${id}, ${status}, 'image/png', 10, ${partner}, 'lk', ${staff}, now(), now() + interval '300 days', now() + interval '300 days')`;
  return id;
}
const get = async (cookie: string) => {
  const r = await L.list.GET(new Request("https://x.test/api/lk/plans", { headers: { cookie } }));
  return { status: r.status, body: (await r.json()) as { items?: Array<{ id: string }>; total?: number; counts?: { all: number; done: number } } };
};
const req = (method: string, id: string, cookie: string, body?: unknown) =>
  new Request(`https://x.test/api/lk/plans/${id}`, { method, headers: { "content-type": "application/json", "x-forwarded-for": ip(), cookie }, ...(body === undefined ? {} : { body: JSON.stringify(body) }) });
const label = async (cookie: string, id: string, text: string) => (await L.one.PATCH(req("PATCH", id, cookie, { label: text }), ctx(id))).status;
const revoke = async (cookie: string, id: string) => (await L.one.DELETE(req("DELETE", id, cookie), ctx(id))).status;
const vector = async (cookie: string, id: string) =>
  (await L.vec.GET(new Request(`https://x.test/api/lk/plans/${id}/vector?format=json`, { headers: { cookie } }), ctx(id))).status;

describe.skipIf(!URL_DB)("«Задания»: агент — только своё; деньги и снятие — по праву (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL_DB!);
    process.env.DATABASE_URL = URL_DB;
    process.env.TRIAL_OWN_KEY = "o".repeat(40);
    process.env.PARTNER_API = "1";
    process.env.TRY_LOGIN = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL_DB!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      list: await import("@/app/api/lk/plans/route"),
      one: await import("@/app/api/lk/plans/[id]/route"),
      vec: await import("@/app/api/lk/plans/[id]/vector/route"),
      lk: await import("@/lib/lk/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);
  const clean = async () => {
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("список: агент — только созданные им (и счётчики чипов свои); администратор и бухгалтер — все задания компании", async () => {
    const c = await company();
    const a1 = await job(c.id, c.staffA);
    const a2 = await job(c.id, c.staffA, "running");
    const b1 = await job(c.id, c.staffB);
    const key = await job(c.id, null);   // задание ключа компании — чужое для обоих агентов
    const ids = async (cookie: string) => (await get(cookie)).body.items!.map((i) => i.id).sort();
    expect(await ids(c.agentA)).toEqual([a1, a2].sort());
    expect(await ids(c.agentB)).toEqual([b1]);
    const all = [a1, a2, b1, key].sort();
    expect(await ids(c.admin)).toEqual(all);
    expect(await ids(c.accountant)).toEqual(all);
    const ca = (await get(c.agentA)).body;
    expect(ca.total).toBe(2);
    expect(ca.counts).toMatchObject({ all: 2, done: 1 });
  });

  it("остановленная компания: агент по-прежнему видит только своё (читает, не правит)", async () => {
    const c = await company(true);
    const a1 = await job(c.id, c.staffA);
    await job(c.id, c.staffB);
    const r = await get(c.agentA);
    expect(r.status).toBe(200);
    expect(r.body.items!.map((i) => i.id)).toEqual([a1]);
  });

  it("«Ваш номер»: администратор — любое; агент — только своё; бухгалтер — нет (право plans.edit)", async () => {
    const c = await company();
    const mine = await job(c.id, c.staffA);
    const other = await job(c.id, c.staffB);
    expect(await label(c.agentA, other, "чужое")).toBe(403);
    expect(await label(c.agentA, mine, "своё")).toBe(200);
    expect(await label(c.accountant, mine, "бух")).toBe(403);
    expect(await label(c.admin, other, "админ")).toBe(200);
    const [row] = await pg`select partner_label as l from trial_jobs where id = ${other}`;
    expect(row!.l).toBe("админ");
    const [row2] = await pg`select partner_label as l from trial_jobs where id = ${mine}`;
    expect(row2!.l).toBe("своё");   // бухгалтер не затёр
  });

  it("«Снять публикацию»: только администратор; агент (даже своё) и бухгалтер — 403 и задание остаётся", async () => {
    const c = await company();
    const mine = await job(c.id, c.staffA);
    expect(await revoke(c.agentA, mine)).toBe(403);
    expect(await revoke(c.accountant, mine)).toBe(403);
    expect((await pg`select partner_revoked_at as r from trial_jobs where id = ${mine}`)[0]!.r).toBeNull();
    expect(await revoke(c.admin, mine)).toBe(200);
    expect((await pg`select partner_revoked_at as r from trial_jobs where id = ${mine}`)[0]!.r).not.toBeNull();
  });

  it("чужая компания — 404, как раньше", async () => {
    const c = await company();
    const d = await company();
    const foreign = await job(d.id, d.staffA);
    expect(await label(c.admin, foreign, "x")).toBe(404);
    expect(await revoke(c.admin, foreign)).toBe(404);
    expect(await vector(c.admin, foreign)).toBe(404);
  });

  it("остановленная компания: «Ваш номер» и «Снять» — 403 company_stopped, как раньше", async () => {
    const c = await company(true);
    const j = await job(c.id, c.staffA);
    expect(await label(c.admin, j, "x")).toBe(403);
    expect(await revoke(c.admin, j)).toBe(403);
  });

  it("«Чертёж»: агенту чужого задания — 403 (своё доходит до проверки готовности: 409, результата в фикстуре нет); администратору и бухгалтеру — как раньше", async () => {
    const c = await company();
    const mine = await job(c.id, c.staffA);
    const other = await job(c.id, c.staffB);
    expect(await vector(c.agentA, other)).toBe(403);
    expect(await vector(c.agentA, mine)).toBe(409);
    expect(await vector(c.admin, other)).toBe(409);
    expect(await vector(c.accountant, other)).toBe(409);
  });
});
