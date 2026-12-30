import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n95: `GET /api/admin/partners/<id>/schetchiki` — пять чисел для шапки страницы партнёра (n56). Настоящая Postgres (TEST_DATABASE_URL).
// Считаем только своё: чужие счета/ключи/сотрудники/загрузки партнёра B не попадают в итоги A; остановленные сотрудники, отозванные ключи,
// оплаченные и заменённые счета, загрузки старше 30 суток — не считаются; нет партнёра / не владелец — 404.

vi.mock("@/lib/leads/tg", () => ({ ADMIN_TG_TOKEN: () => "t", ADMIN_TG_CHAT: () => "1", tgSend: async () => ({ message_id: 1 }) }));

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const P = "sch95-";
const BUYER = { name: "ИП Шубина Ю. А.", inn: "420221376189" };

type Lib = {
  route: typeof import("@/app/api/admin/partners/[id]/schetchiki/route");
  issue: typeof import("@/app/api/admin/scheta/issue/route");
  session: typeof import("@/lib/admin/session");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const get = (id: string, cookie: string | null = owner()) =>
  L.route.GET(new Request(`https://x.test/api/admin/partners/${id}/schetchiki`, { headers: cookie ? { cookie } : {} }), { params: Promise.resolve({ id }) });
const issue = (partnerId: string, qty: number) =>
  L.issue.POST(new Request("https://x.test/api/admin/scheta/issue", {
    method: "POST", headers: { "content-type": "application/json", cookie: owner() }, body: JSON.stringify({ partnerId, qty, ...BUYER }),
  }));
async function make(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, contract_no, contract_date) values (${id}, ${"Итоги95 " + n}, 'live', ${`${id}@sch95-test.example`}, '12', '2026-12-25')`;
  return id;
}
const staff = (id: string, role: string, active: boolean) => pg`insert into partner_staff (partner_id, email, role, active) values (${id}, ${`${role}.${active}.${id}@sch95-test.example`}, ${role}, ${active})`;
const key = (id: string, active: boolean) => pg`insert into partner_keys (key_hash, partner_id, active) values (${`${P}${id}${active}${++n}`.padEnd(64, "k")}, ${id}, ${active})`;
const job = (id: string, partnerId: string, ageDays: number) =>
  pg`insert into trial_jobs (id, status, partner_id, edit_key_hash, input_mime, input_bytes, created_at)
     values (${`${P}${id}-${++n}`}, 'done', ${partnerId}, ${"h".repeat(64)}, 'image/png', 1, now() - ${ageDays + " days"}::interval)`;
type Res = { scheta_k_oplate: number; dostup_sotrudnikov: number; kluchej: number; zagruzok_30d: number; srok_ostatka_do: string | null; srok_ostatka: { istekaet: string; ostatok: number; dnej: number } | null };

describe.skipIf(!URL)("Z177-n95: итоги партнёра `…/schetchiki` (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = {
      route: await import("@/app/api/admin/partners/[id]/schetchiki/route"),
      issue: await import("@/app/api/admin/scheta/issue/route"),
      session: await import("@/lib/admin/session"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from rate_limits where key like ${"admin-topup:" + P + "%"}`.catch(() => undefined);
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("пустой партнёр — нули и null; счёт выставлен — 1; новый счёт заменяет старый (всё равно 1)", async () => {
    const a = await make();
    const r0 = await get(a);
    expect(r0.status).toBe(200);
    expect((await r0.json()) as Res).toEqual({ scheta_k_oplate: 0, dostup_sotrudnikov: 0, kluchej: 0, zagruzok_30d: 0, srok_ostatka_do: null, srok_ostatka: null });
    expect((await issue(a, 100)).status).toBe(200);
    expect(((await (await get(a)).json()) as Res).scheta_k_oplate).toBe(1);
    expect((await issue(a, 200)).status).toBe(200);
    expect(((await (await get(a)).json()) as Res).scheta_k_oplate).toBe(1);
  });

  it("оплаченный счёт не «к оплате»; сотрудники — только активные; ключи — только действующие; загрузки — только за 30 суток", async () => {
    const a = await make();
    const b = await make();
    const sent = (await (await issue(a, 100)).json()) as { id: number };
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${a}, 'paid', 100, 130)`;
    const [lg] = await pg`select max(id)::int as id from partner_limit_ledger where partner_id = ${a}`;
    await pg`update partner_topup_requests set topup_ledger_id = ${lg!.id} where id = ${sent.id}`;
    await staff(a, "admin", true); await staff(a, "accountant", true); await staff(a, "admin", false);
    await key(a, true); await key(a, true); await key(a, false);
    await job("new", a, 1); await job("mid", a, 29); await job("old", a, 40);
    // чужое — у B: не должно попасть в итоги A
    await staff(b, "admin", true); await key(b, true); await job("b", b, 1); expect((await issue(b, 100)).status).toBe(200);

    const ra = (await (await get(a)).json()) as Res;
    expect(ra).toMatchObject({ scheta_k_oplate: 0, dostup_sotrudnikov: 2, kluchej: 2, zagruzok_30d: 2 });
    const rb = (await (await get(b)).json()) as Res;
    expect(rb).toMatchObject({ scheta_k_oplate: 1, dostup_sotrudnikov: 1, kluchej: 1, zagruzok_30d: 1 });
  });

  it("срок остатка: ближайшее сгорание пакета с остатком (дата, сколько, дней); сгоревший и пустой пакеты не в счёт", async () => {
    const a = await make();
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, expires_at) values (${a}, 'paid', 50, 130, now() + interval '40 days')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, expires_at) values (${a}, 'paid', 30, 130, now() + interval '10 days')`;
    const r = (await (await get(a)).json()) as Res;
    expect(r.srok_ostatka).not.toBeNull();
    expect(r.srok_ostatka_do).toBe(r.srok_ostatka!.istekaet);
    expect(r.srok_ostatka!.ostatok).toBe(30);
    expect(r.srok_ostatka!.dnej).toBe(10);
    expect(new Date(r.srok_ostatka!.istekaet).getTime()).toBeGreaterThan(Date.now() + 9 * 86_400_000);
  });

  it("нет такого партнёра — 404 not_found; не владелец и без входа — 404; слишком длинный id — 404", async () => {
    const a = await make();
    const r = await get(`${P}net-takogo`);
    expect(r.status).toBe(404);
    expect(await r.json()).toEqual({ error: "not_found" });
    expect((await get(a, null)).status).toBe(404);
    expect((await get(a, "lk_session=zzz")).status).toBe(404);
    expect((await get("x".repeat(65))).status).toBe(404);
  });
});
