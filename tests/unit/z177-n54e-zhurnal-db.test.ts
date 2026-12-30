import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z177-n54е: `GET /api/admin/zhurnal?partner_id=` — журнал ОДНОГО партнёра по точному id (находка a1 №8: «ТЕСТ-Н3» цепляло «ТЕСТ-Н38»). Настоящая Postgres (TEST_DATABASE_URL).
// «Всё / Настройки / Просмотры», страницы по 20, чужие записи не видны, не владелец — 404, нет partner_id — 400, нет партнёра — 404.

vi.mock("@/lib/leads/tg", () => ({ ADMIN_TG_TOKEN: () => "t", ADMIN_TG_CHAT: () => "1", tgSend: async () => ({ message_id: 1 }) }));

const URL = process.env.TEST_DATABASE_URL;
const KEY = "o".repeat(40);
const P = "zh54-";

type Item = { id: number; kogda: string; kto: string | null; kod: string; chto: string; vid: string; podrobno: string | null };
type Res = { partner_id: string; vid: string; items: Item[]; total: number; page: number; pages: number };
type Lib = { route: typeof import("@/app/api/admin/zhurnal/route"); session: typeof import("@/lib/admin/session") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;

const owner = () => `${L.session.ADMIN_COOKIE}=${L.session.signAdminToken(Date.now())!}`;
const get = (qs: string, cookie: string | null = owner()) => L.route.GET(new Request(`https://x.test/api/admin/zhurnal${qs}`, { headers: cookie ? { cookie } : {} }));
const ok = async (qs: string): Promise<Res> => (await (await get(qs)).json()) as Res;
const partner = (id: string, name: string) =>
  pg`insert into partners (id, name, mode, email, contract_no, contract_date) values (${id}, ${name}, 'live', ${`${id}@zh54-test.example`}, '12', '2026-12-25')`;
const rec = (id: string, action: string, detail: Record<string, unknown>, actor: string | null, minAgo: number) =>
  pg`insert into admin_audit_log (action, partner_id, detail, actor, at) values (${action}, ${id}, ${JSON.stringify(detail)}::jsonb, ${actor}, now() - ${minAgo + " minutes"}::interval)`;

describe.skipIf(!URL)("Z177-n54е: журнал партнёра по id (real postgres)", () => {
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
    L = { route: await import("@/app/api/admin/zhurnal/route"), session: await import("@/lib/admin/session") };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    await pg`delete from rate_limits where key like ${"admin:ip:%"}`.catch(() => undefined);
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("только свои записи: «ТЕСТ-Н3» не цепляет «ТЕСТ-Н38»; видны оба вида, порядок — новые сверху", async () => {
    await partner(`${P}n3`, "ТЕСТ-Н3");
    await partner(`${P}n38`, "ТЕСТ-Н38");
    await rec(`${P}n3`, "uploads.open", { job: "5yTOqfAAAAAAAAAA" }, "+7 900 ***-**-67", 1);
    await rec(`${P}n3`, "partner.invoice", { invoiceNo: 1834, qty: 6 }, "+7 900 ***-**-67", 5);
    await rec(`${P}n3`, "partner.code", { staffId: 4 }, "админ", 9);
    await rec(`${P}n3`, "partner.package", { size: 20, delta: 20 }, null, 20);
    await rec(`${P}n38`, "partner.invoice", { invoiceNo: 999, qty: 1 }, "админ", 2);
    const a = await ok(`?partner_id=${P}n3`);
    expect(a).toMatchObject({ partner_id: `${P}n3`, vid: "vse", total: 4, page: 1, pages: 1 });
    expect(a.items.map((x) => [x.chto, x.podrobno, x.vid])).toEqual([
      ["Просмотр", expect.any(String), "prosmotry"],
      ["Счёт", "1834 · 6", "nastrojki"],
      ["Код", "сотрудник 4", "nastrojki"],
      ["Пакет", "+20", "nastrojki"],
    ]);
    expect(a.items.map((x) => x.kto)).toEqual(["+7 900 ***-**-67", "+7 900 ***-**-67", "админ", null]);
    expect(a.items.every((x) => !JSON.stringify(x).includes("999"))).toBe(true);
    const b = await ok(`?partner_id=${P}n38`);
    expect(b.total).toBe(1);
    expect(b.items[0]).toMatchObject({ chto: "Счёт", podrobno: "999 · 1" });
  });

  it("«Настройки» и «Просмотры» делят записи без остатка; неизвестное значение vid = «Всё»", async () => {
    await partner(`${P}a`, "A");
    await rec(`${P}a`, "uploads.open", { job: "j1" }, "админ", 1);
    await rec(`${P}a`, "uploads.export", { rows: 12 }, "админ", 2);
    await rec(`${P}a`, "uploads.key_show", { job: "j2" }, "админ", 3);
    await rec(`${P}a`, "uploads.test_mark", { job: "j3", test: true }, "админ", 4);
    await rec(`${P}a`, "partner.predely", { max: 40 }, "админ", 5);
    await rec(`${P}a`, "partner.dogovor_zagruzka", { file: "dogovor.pdf" }, "админ", 6);
    const vse = await ok(`?partner_id=${P}a`);
    const nast = await ok(`?partner_id=${P}a&vid=nastrojki`);
    const pros = await ok(`?partner_id=${P}a&vid=prosmotry`);
    expect([vse.total, nast.total, pros.total]).toEqual([6, 3, 3]);
    expect(pros.items.map((x) => x.chto).sort()).toEqual(["Выгрузка", "Просмотр", "Просмотр"]);
    expect(pros.items.find((x) => x.chto === "Выгрузка")!.podrobno).toBe("12 строк");
    expect(nast.items.map((x) => x.chto).sort()).toEqual(["Договор", "Метка «тест»", "Пределы"]);
    expect(nast.items.find((x) => x.chto === "Договор")!.podrobno).toBe("dogovor.pdf");
    expect([...nast.items, ...pros.items].map((x) => x.id).sort()).toEqual(vse.items.map((x) => x.id).sort());
    expect((await ok(`?partner_id=${P}a&vid=чушь`)).vid).toBe("vse");
  });

  it("страницы по 20: вторая страница, страница за пределом — последняя", async () => {
    await partner(`${P}p`, "P");
    for (let i = 0; i < 25; i++) await rec(`${P}p`, "partner.adjust", { qty: i, reason: "r" }, "админ", i + 1);
    const p1 = await ok(`?partner_id=${P}p`);
    const p2 = await ok(`?partner_id=${P}p&page=2`);
    expect([p1.items.length, p2.items.length, p1.pages, p2.page]).toEqual([20, 5, 2, 2]);
    expect(new Set([...p1.items, ...p2.items].map((x) => x.id)).size).toBe(25);
    expect((await ok(`?partner_id=${P}p&page=99`)).page).toBe(2);
  });

  it("не владелец и без входа — 404; нет partner_id — 400; нет такого партнёра — 404; пустой журнал — пустой список", async () => {
    await partner(`${P}e`, "E");
    expect((await get(`?partner_id=${P}e`, null)).status).toBe(404);
    expect((await get(`?partner_id=${P}e`, "lk_session=zzz")).status).toBe(404);
    expect((await get("")).status).toBe(400);
    expect((await get(`?partner_id=${"x".repeat(65)}`)).status).toBe(400);
    const r = await get(`?partner_id=${P}net-takogo`);
    expect(r.status).toBe(404);
    expect(await r.json()).toEqual({ error: "not_found" });
    expect(await ok(`?partner_id=${P}e`)).toMatchObject({ items: [], total: 0, page: 1, pages: 1 });
  });
});
