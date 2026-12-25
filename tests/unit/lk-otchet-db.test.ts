import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z134, этап 2: отчёт «планировки за период по офисам и ключам» с выгрузкой для акта — на НАСТОЯЩЕЙ Postgres. Только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lkst-";

type Lib = {
  otchet: typeof import("@/app/api/lk/otchet/route");
  lk: typeof import("@/lib/lk/session");
  code: typeof import("@/lib/lk/login-code");
  auth: typeof import("@/lib/lk/auth");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `198.51.100.${1 + Math.floor(Math.random() * 250)}`;
const hdr = (cookie: string | null, extra: Record<string, string> = {}) => ({ "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra });
const report = (cookie: string | null, q = "") => L.otchet.GET(new Request(`https://x.test/api/lk/otchet${q}`, { headers: hdr(cookie) }));
const phoneOf = (): string => `7900${String(Math.floor(Math.random() * 1e7)).padStart(7, "0")}`;
const bodyJson = async (r: Response) => (await r.json()) as Record<string, unknown>;

/** Партнёр и его первый сотрудник-администратор (телефон — свой). */
async function make(name: string, role: "admin" | "accountant" = "admin"): Promise<{ id: string; staffId: number; cookie: string; phone: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  const phone = phoneOf();
  await pg`insert into partners (id, name, mode, phone) values (${id}, ${name}, 'live', ${phone})`;
  const [s] = await pg`insert into partner_staff (partner_id, phone, role) values (${id}, ${phone}, ${role}) returning id`;
  const staffId = Number(s!.id);
  return { id, staffId, phone, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(staffId, Date.now())!}` };
}
const cookieOf = (staffId: number) => `${L.lk.LK_COOKIE}=${L.lk.signLkToken(staffId, Date.now())!}`;

/** Задание партнёра с офисом и ключом + строки журнала (charge/extend) на заданную дату по Москве (полдень). */
async function spent(partner: string, o: { office?: string | null; key?: string | null; kind?: "charge" | "extend"; at: string }): Promise<void> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, partner_office, partner_key_hash)
    values (${id}, 'done', 'image/png', 10, ${partner}, ${`ref-${n}`}, ${o.office ?? null}, ${o.key ?? null})`;
  const kind = o.kind ?? "charge";
  await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at)
    values (${partner}, ${kind}, ${kind === "charge" ? 0 : -1}, ${id}, (${o.at}::timestamp at time zone 'Europe/Moscow'))`;
}
const key = async (partner: string, hash: string, label: string | null, active = true) =>
  pg`insert into partner_keys (key_hash, partner_id, label, hint, active, scopes) values (${hash}, ${partner}, ${label}, ${"rl_live_" + hash.slice(0, 4) + "…ABCD"}, ${active}, array['api']::text[])`;

describe.skipIf(!URL)("отчёт по офисам и ключам (real postgres)", () => {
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
      otchet: await import("@/app/api/lk/otchet/route"),
      lk: await import("@/lib/lk/session"),
      code: await import("@/lib/lk/login-code"),
      auth: await import("@/lib/lk/auth"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from lk_login_links where staff_id in (select id from partner_staff where partner_id like ${P + "%"})`;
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

  it("отчёт: планировки и продления за период по офисам и ключам; сутки по Москве; чужой партнёр и другой период не попадают; без офиса и без ключа — отдельные строки", async () => {
    const a = await make("A");
    const b = await make("B");
    await key(a.id, "a1".repeat(32), "Тюмень-1");
    await key(a.id, "b2".repeat(32), null);
    await key(a.id, "c3".repeat(32), "Старый", false);
    const K1 = "a1".repeat(32), K2 = "b2".repeat(32), K3 = "c3".repeat(32);
    await spent(a.id, { office: "tyumen-1", key: K1, at: "2026-12-10 12:00" });
    await spent(a.id, { office: "tyumen-1", key: K1, at: "2026-12-11 12:00" });
    await spent(a.id, { office: "tyumen-1", key: K1, kind: "extend", at: "2026-12-12 12:00" });
    await spent(a.id, { office: "tyumen-2", key: K2, at: "2026-12-12 12:00" });
    await spent(a.id, { office: null, key: K3, at: "2026-12-13 12:00" });
    await spent(a.id, { office: "tyumen-2", key: null, at: "2026-12-14 12:00" });                         // принято до учёта ключей
    await spent(a.id, { office: "tyumen-1", key: K1, at: "2026-11-30 23:30" });                           // вне периода (ноябрь)
    await spent(a.id, { office: "tyumen-1", key: K1, at: "2027-01-01 00:30" });                           // вне периода (январь, по Москве)
    await spent(b.id, { office: "tyumen-1", key: K1, at: "2026-12-10 12:00" });                           // чужой партнёр
    const r = await report(a.cookie, "?from=2026-12-01&to=2026-12-31");
    expect(r.status).toBe(200);
    const rep = (await bodyJson(r)) as { rows: { office: string; key: string | null; keyActive: boolean; plans: number; extends: number }[]; totalPlans: number; totalExtends: number };
    expect(rep.rows.map((x) => [x.office, x.key, x.keyActive, x.plans, x.extends])).toEqual([
      ["tyumen-1", "Тюмень-1", true, 2, 1],
      ["tyumen-2", `rl_live_b2b2…ABCD`, true, 1, 0],
      ["tyumen-2", null, true, 1, 0],
      ["", "Старый", false, 1, 0],
    ]);
    expect([rep.totalPlans, rep.totalExtends]).toEqual([5, 1]);
    // границы суток по Москве: 31 декабря 23:30 МСК — декабрь, 1 января 00:30 МСК — уже январь
    await spent(a.id, { office: "x", key: K1, at: "2026-12-31 23:30" });
    const dec = (await bodyJson(await report(a.cookie, "?from=2026-12-31&to=2026-12-31"))) as { totalPlans: number };
    expect(dec.totalPlans).toBe(1);
    const jan = (await bodyJson(await report(a.cookie, "?from=2027-01-01&to=2027-01-01"))) as { totalPlans: number };
    expect(jan.totalPlans).toBe(1);
    // у чужого партнёра — только его
    const rb = (await bodyJson(await report(b.cookie, "?from=2026-12-01&to=2026-12-31"))) as { totalPlans: number };
    expect(rb.totalPlans).toBe(1);
  });

  it("отчёт: CSV для акта (BOM, «;», итого), кривой и слишком длинный период — 400, без сессии — 401, без дат — текущий месяц; формулы в названии ключа не исполняются", async () => {
    const a = await make("A");
    await key(a.id, "d4".repeat(32), "=SUM(A1)");
    await spent(a.id, { office: "of-1", key: "d4".repeat(32), at: "2026-12-10 12:00" });
    await spent(a.id, { office: "of-1", key: "d4".repeat(32), kind: "extend", at: "2026-12-11 12:00" });
    const r = await report(a.cookie, "?from=2026-12-01&to=2026-12-31&format=csv");
    expect([r.status, r.headers.get("content-type"), r.headers.get("content-disposition")]).toEqual([200, "text/csv; charset=utf-8", 'attachment; filename="planirovki-2026-12-01_2026-12-31.csv"']);
    const bytes = new Uint8Array(await r.arrayBuffer());
    expect([...bytes.slice(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);                                             // BOM: Excel открывает кириллицу сразу
    const lines = new TextDecoder().decode(bytes).trimEnd().split("\r\n");
    expect(lines[0]).toBe("Планировки за период 01.12.2026 – 31.12.2026 (по Москве)");
    expect(lines[1]).toBe("Офис;Ключ;Планировок;Продлений тура;Списано из пакета");
    expect(lines[2]).toBe("of-1;'=SUM(A1);1;1;2");
    expect(lines[3]).toBe("Итого;;1;1;2");
    for (const q of ["?from=2026-12-31&to=2026-12-01", "?from=2026-02-30&to=2026-03-01", "?from=2025-01-01&to=2026-12-31", "?from=abc&to=2026-12-01"]) {
      const bad = await report(a.cookie, q);
      expect([q, bad.status, (await bodyJson(bad)).error]).toEqual([q, 400, "bad_period"]);
    }
    expect((await report(null)).status).toBe(401);
    expect((await report(a.cookie)).status).toBe(200);                                                    // без дат — текущий месяц
    const acc = await make("Бухгалтерия", "accountant");
    expect((await report(acc.cookie)).status).toBe(200);                                                  // отчёт видит и бухгалтер
  });
});
