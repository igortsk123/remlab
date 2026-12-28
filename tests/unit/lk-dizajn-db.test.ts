import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { validPng as png } from "./_trial-helpers";
import { vectorFixture } from "./_partner-vector-fixture";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Четыре экрана «Дизайн кабинета» (Z134, макеты r7 № 1–5) на НАСТОЯЩЕЙ Postgres: загрузка из кабинета, чертёж, «История» партнёра (остаток после каждой строки,
// фильтры, месяц, Excel), «Оплата пришла» / «Корректировка» / «Остановить доступ» в «Админе». Гоняется только при TEST_DATABASE_URL, иначе пропускается.

const URL = process.env.TEST_DATABASE_URL;
const DIR = path.join(process.cwd(), ".vitest", `lk-dizajn-db-${process.pid}`);
const KEY = "o".repeat(40);
const P = "dzj";

type Lib = {
  plans: typeof import("@/app/api/lk/plans/route");
  vec: typeof import("@/app/api/lk/plans/[id]/vector/route");
  hist: typeof import("@/app/api/lk/istoriya/route");
  nach: typeof import("@/app/api/admin/partners/[id]/nachisleniya/route");
  dostup: typeof import("@/app/api/admin/partners/[id]/dostup/route");
  scheta: typeof import("@/app/api/admin/scheta/route");
  lk: typeof import("@/lib/lk/session");
  adm: typeof import("@/lib/admin/session");
  nl: typeof import("@/lib/admin/nachisleniya");
  papiVec: typeof import("@/app/api/partner/v1/plans/[id]/vector/route");
  keys: typeof import("@/lib/partner-api/keys");
  uploads: typeof import("@/lib/partner-api/uploads");
  cabUpload: typeof import("@/lib/lk/upload");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let ip = 0;

const adminCookie = () => `${L.adm.ADMIN_COOKIE}=${L.adm.signAdminToken(Date.now())!}`;
const ctx = (id: string) => ({ params: Promise.resolve({ id }) });
const today = () => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Moscow" }).format(new Date());

async function make(name: string, o: { size?: number; mode?: "test" | "live"; stopped?: boolean } = {}): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  await pg`insert into partners (id, name, mode, email, stopped) values (${id}, ${name}, ${o.mode ?? "test"}, ${`${id}@dzj-test.example`}, ${o.stopped ?? false})`;
  if ((o.size ?? 10) > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${id}, 'test', ${o.size ?? 10})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@dzj-test.example`}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}

const upload = (cookie: string | null, bytes = png(2048), name = "plan.png") => {
  const fd = new FormData();
  fd.append("file", new Blob([new Uint8Array(bytes)]), name);
  const headers: Record<string, string> = { "x-forwarded-for": `10.2.${Math.floor(++ip / 200)}.${ip % 200}`, origin: "https://x.test" };
  if (cookie) headers.cookie = cookie;
  return L.plans.POST(new Request("https://x.test/api/lk/plans", { method: "POST", body: fd, headers }));
};
const vec = (cookie: string | null, id: string, qs = "") => L.vec.GET(new Request(`https://x.test/api/lk/plans/${id}/vector${qs}`, { headers: cookie ? { cookie } : {} }), ctx(id));
const hist = (cookie: string | null, qs = "") => L.hist.GET(new Request(`https://x.test/api/lk/istoriya${qs}`, { headers: cookie ? { cookie } : {} }));
const nachGet = (id: string, cookie: string | null = adminCookie(), qs = "") => L.nach.GET(new Request(`https://x.test/api/admin/partners/${id}/nachisleniya${qs}`, { headers: cookie ? { cookie } : {} }), ctx(id));
const nachPost = (id: string, body: unknown, cookie: string | null = adminCookie()) =>
  L.nach.POST(new Request(`https://x.test/api/admin/partners/${id}/nachisleniya`, { method: "POST", headers: { "content-type": "application/json", origin: "https://x.test", host: "x.test", ...(cookie ? { cookie } : {}) }, body: JSON.stringify(body) }), ctx(id));
const dostup = (id: string, body: unknown, cookie: string | null = adminCookie()) =>
  L.dostup.POST(new Request(`https://x.test/api/admin/partners/${id}/dostup`, { method: "POST", headers: { "content-type": "application/json", origin: "https://x.test", host: "x.test", ...(cookie ? { cookie } : {}) }, body: JSON.stringify(body) }), ctx(id));

/** Счёт партнёра на N планировок по цене `unit`: как после «Пополнить пакет» + «Выставить счёт». */
async function invoice(partner: string, nomer: string, qty: number, unit: number, status: "open" | "cancelled" = "open", date = today()): Promise<number> {
  const [r] = await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub, status, invoice_no, invoice_date)
    values (${partner}, ${qty}, ${unit}, ${qty * unit}, ${status}, ${nomer}, ${date}::date) returning id`;
  return Number(r!.id);
}

type Row = { id: string; kind: string; label: string; qty: number; balance: number; who: string; basis: string };
type Led = { rows: Row[]; total: number; balance: number; months: string[] };
const ledgerJson = async (cookie: string, qs = ""): Promise<Led> => (await hist(cookie, qs)).json() as Promise<Led>;

async function job(partner: string, o: { status?: string; until?: number; revoked?: boolean; result?: boolean } = {}): Promise<string> {
  const id = `${P}${Math.random().toString(36).slice(2, 12)}${String(++n).padStart(5, "0")}`.slice(0, 22).padEnd(22, "x");
  await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, partner_ref, result, result_version, result_expires_at, partner_revoked_at)
    values (${id}, ${o.status ?? "done"}, 'image/png', 10, ${partner}, ${"ref-" + id.slice(0, 6)}, ${o.result === false ? null : pg.json(vectorFixture() as never)}, 1,
      now() + ${(o.until ?? 30) * 24 * 60 + " minutes"}::interval, ${o.revoked ? pg`now()` : null})`;
  return id;
}

describe.skipIf(!URL)("дизайн кабинета: загрузка, чертёж, история, оплата, остановка (real postgres)", () => {
  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.TRIAL_DIR = DIR;
    process.env.TRIAL_OWN_KEY = KEY;
    process.env.PARTNER_API = "1";
    process.env.TRIAL_KEY_SECRET = Buffer.alloc(32, 7).toString("base64");   // Z177: приём из кабинета сохраняет ключ правки (канал lk редактируемый) — нужен секрет
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      for (const f of (await fs.readdir(initDir)).filter((x) => /^08[01]-.*\.sql$/.test(x)).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));   // повторное применение — идемпотентно
    });
    L = {
      plans: await import("@/app/api/lk/plans/route"),
      vec: await import("@/app/api/lk/plans/[id]/vector/route"),
      hist: await import("@/app/api/lk/istoriya/route"),
      nach: await import("@/app/api/admin/partners/[id]/nachisleniya/route"),
      dostup: await import("@/app/api/admin/partners/[id]/dostup/route"),
      scheta: await import("@/app/api/admin/scheta/route"),
      lk: await import("@/lib/lk/session"),
      adm: await import("@/lib/admin/session"),
      nl: await import("@/lib/admin/nachisleniya"),
      papiVec: await import("@/app/api/partner/v1/plans/[id]/vector/route"),
      keys: await import("@/lib/partner-api/keys"),
      uploads: await import("@/lib/partner-api/uploads"),
      cabUpload: await import("@/lib/lk/upload"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_keys where partner_id like ${P + "%"}`;
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
    await fs.rm(DIR, { recursive: true, force: true }).catch(() => undefined);
  });

  // ───── 1. «Загрузить планировку» ─────

  it("загрузка из кабинета: принято (201), в пакете −1 и строка «Списание»; нет входа — 401; не картинка — 4xx без списания", async () => {
    const a = await make("А", { size: 3 });
    expect((await upload(null)).status).toBe(401);
    const r = await upload(a.cookie);
    expect(r.status).toBe(201);
    const j = (await r.json()) as { id: string; short: string; status: string; remaining: number };
    expect(j).toMatchObject({ status: "queued", remaining: 2 });
    expect(j.short).toBe(j.id.slice(0, 6));
    const [row] = await pg`select partner_id, partner_ref from trial_jobs where id = ${j.id}`;
    expect(row).toMatchObject({ partner_id: a.id, partner_ref: `lk-${j.id}` });
    expect(Number((await pg`select coalesce(sum(qty),0)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(2);
    const bad = await upload(a.cookie, Buffer.from("это не картинка, а текст"), "x.txt");
    expect(bad.status).toBeGreaterThanOrEqual(400);
    expect(bad.status).toBeLessThan(500);
    expect(Number((await pg`select coalesce(sum(qty),0)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(2);
  });

  it("пакет кончился — 402 и ничего не списано; остановленный партнёр не загружает — 403 company_stopped (Р2)", async () => {
    const a = await make("А", { size: 0 });
    const r = await upload(a.cookie);
    expect([r.status, ((await r.json()) as { error: string }).error]).toEqual([402, "limit_exhausted"]);
    expect((await pg`select id from trial_jobs where partner_id = ${a.id}`).length).toBe(0);
    const s = await make("С", { size: 5, stopped: true });
    expect((await upload(s.cookie)).status).toBe(403);   // Р2 (28.12): остановленная компания — чтение 200, изменение 403 company_stopped
    expect((await pg`select id from trial_jobs where partner_id = ${s.id}`).length).toBe(0);
  });

  it("чужой партнёр не загружает «за другого»: задание записывается на владельца сессии", async () => {
    const a = await make("А");
    const b = await make("Б");
    const r = (await (await upload(a.cookie)).json()) as { id: string };
    expect((await pg`select partner_id from trial_jobs where id = ${r.id}`)[0]!.partner_id).toBe(a.id);
    expect((await pg`select id from trial_jobs where partner_id = ${b.id}`).length).toBe(0);
  });

  // ───── «Чертёж» ─────

  it("«Чертёж»: свой готовый — SVG и JSON; чужой и несуществующий — 404; не готов, снят, срок вышел — 409; нет входа — 401; формат — svg|json", async () => {
    const a = await make("А");
    const b = await make("Б");
    const done = await job(a.id);
    const svg = await vec(a.cookie, done);
    expect([svg.status, svg.headers.get("content-type")]).toEqual([200, "image/svg+xml; charset=utf-8"]);
    expect(await svg.text()).toMatch(/<svg/);
    const js = await vec(a.cookie, done, "?format=json&download=1");
    expect(js.status).toBe(200);
    expect(js.headers.get("content-disposition")).toContain("attachment");
    expect(((await js.json()) as { planId: string }).planId).toBe(done);
    expect((await vec(b.cookie, done)).status).toBe(404);
    expect((await vec(a.cookie, `${P}nope${"0".repeat(13)}`)).status).toBe(404);
    expect((await vec(null, done)).status).toBe(401);
    expect((await vec(a.cookie, done, "?format=pdf")).status).toBe(400);
    for (const o of [{ status: "queued", result: false }, { revoked: true }, { until: -1 }]) expect([JSON.stringify(o), (await vec(a.cookie, await job(a.id, o))).status]).toEqual([JSON.stringify(o), 409]);
  });

  // ───── 4. «История» партнёра ─────

  it("«История»: каждая строка с остатком после неё; остаток последней = остаток на экране «Лимит»; «Списание» ничего лишнего (charge скрыт)", async () => {
    const a = await make("А", { size: 0 });
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, note) values (${a.id}, 'paid', 100, 120, 'по счёту № Т-1')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'reserve', -1, ${"j1" + P}), (${a.id}, 'reserve', -1, ${"j2" + P}), (${a.id}, 'refund', 1, ${"j1" + P})`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'charge', 0, ${"j2" + P})`;
    const l = await ledgerJson(a.cookie);
    expect(l.rows.map((r) => [r.kind, r.qty, r.balance]).reverse()).toEqual([["paid", 100, 100], ["reserve", -1, 99], ["reserve", -1, 98], ["refund", 1, 99]]);
    expect(l.balance).toBe(99);
    expect(l.rows[0]!.balance).toBe(l.balance);
    expect(l.total).toBe(4);
  });

  it("«История»: фильтры Покупки / Списания / Возвраты не ломают остаток (он считается по всей истории), месяц по Москве, «Все» по умолчанию", async () => {
    const a = await make("А", { size: 0 });
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, created_at) values (${a.id}, 'paid', 50, 120, '2026-10-15 12:00+00')`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${a.id}, 'reserve', -1, ${"k1" + P}, '2026-11-30 21:30+00')`;   // 00:30 1 декабря по Москве
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${a.id}, 'refund', 1, ${"k1" + P}, '2026-12-02 09:00+00')`;
    const buy = await ledgerJson(a.cookie, "?filter=buy");
    expect(buy.rows.map((r) => [r.kind, r.balance])).toEqual([["paid", 50]]);
    const use = await ledgerJson(a.cookie, "?filter=use");
    expect(use.rows.map((r) => [r.kind, r.balance])).toEqual([["reserve", 49]]);                  // остаток после строки — с учётом покупки, а не «с нуля»
    const ref = await ledgerJson(a.cookie, "?filter=refund");
    expect(ref.rows.map((r) => [r.kind, r.balance])).toEqual([["refund", 50]]);
    const dec = await ledgerJson(a.cookie, "?month=2026-12");
    expect(dec.rows.map((r) => r.kind).sort()).toEqual(["refund", "reserve"]);                     // 30 ноября 21:30 UTC — уже декабрь по Москве
    expect(dec.months).toEqual(expect.arrayContaining(["2026-10", "2026-12"]));
    expect((await ledgerJson(a.cookie, "?month=not-a-month")).rows.length).toBe(3);               // мусор в месяце = «все месяцы», не 500
  });

  it("«История»: только своё; партнёру не отдаются «кто» и «основание»; нет входа — 401", async () => {
    const a = await make("А", { size: 7 });
    const b = await make("Б", { size: 9 });
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, note) values (${a.id}, 'adjust', 2, 'внутренняя причина')`;
    expect((await hist(null)).status).toBe(401);
    const txt = await (await hist(a.cookie)).text();
    const j = JSON.parse(txt) as Led;
    expect(j.balance).toBe(9);
    expect(j.rows.every((r) => r.who === "" && r.basis === "")).toBe(true);
    expect(j.rows.map((r) => r.qty).sort()).toEqual([2, 7]);
    const jb = (await (await hist(b.cookie)).json()) as Led;
    expect(jb.rows.map((r) => r.qty)).toEqual([9]);
  });

  it("«Скачать в Excel»: CSV с BOM и разделителем «;», остаток в каждой строке, без чужих и служебных столбцов", async () => {
    const a = await make("А", { size: 5 });
    await make("Б", { size: 77 });
    const r = await hist(a.cookie, "?format=csv");
    expect([r.status, r.headers.get("content-type")]).toEqual([200, "text/csv; charset=utf-8"]);
    expect(r.headers.get("content-disposition")).toMatch(/attachment; filename="istoriya-\d{4}-\d\d-\d\d\.csv"/);
    const raw = Buffer.from(await r.arrayBuffer());
    expect([...raw.subarray(0, 3)]).toEqual([0xef, 0xbb, 0xbf]);                                   // BOM — чтобы Excel не ломал кириллицу
    const t = raw.toString("utf8");
    const lines = t.slice(1).trim().split(/\r?\n/);
    expect(lines[0]).toContain(";");
    expect(lines.length).toBe(2);
    expect(t).not.toMatch(/77|Кто|Основание/);
    // r7: число колонок в каждой строке = заголовку (5 у партнёра), значение «Кто» («Владелец», «API», «система») в файл не попадает
    const cols = (s: string) => s.split(";").length;
    expect(cols(lines[0]!)).toBe(5);
    expect(lines.map(cols)).toEqual([5, 5]);
    expect(t).not.toMatch(/Владелец|Кабинет|API|система/);
  });

  it("загрузка из кабинета: остановленному партнёру отказ 403 company_stopped (Р2) и на втором рубеже (прямой вызов, когда сессия ещё жива), задание и списание не создаются", async () => {
    const s = await make("С", { size: 5, stopped: true });
    const fd = new FormData();
    fd.append("file", new Blob([new Uint8Array(png(2048))]), "plan.png");
    const res = await L.cabUpload.cabinetUpload(new Request("https://x.test/api/lk/plans", { method: "POST", body: fd, headers: { origin: "https://x.test" } }), s.id);
    expect([res.status, res.body]).toEqual([403, { error: "company_stopped" }]);
    // отказ — ДО чтения файла: даже «не картинка» получает 403, а не 415 (иначе остановленный тратил бы наш разбор файла)
    const bad = new FormData();
    bad.append("file", new Blob([new Uint8Array(Buffer.from("это не картинка"))]), "x.txt");
    const res2 = await L.cabUpload.cabinetUpload(new Request("https://x.test/api/lk/plans", { method: "POST", body: bad, headers: { origin: "https://x.test" } }), s.id);
    expect([res2.status, res2.body]).toEqual([403, { error: "company_stopped" }]);
    expect((await pg`select id from trial_jobs where partner_id = ${s.id}`).length).toBe(0);
    expect((await pg`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${s.id}`)[0]!.n).toBe(5);
  });

  // ───── 2. «Оплата пришла» ─────

  it("«Оплата пришла»: +N по цене счёта, счёт закрыт с датой и № платёжки, партнёр стал платным, запись в журнале действий; строка видна в «Истории» партнёра", async () => {
    const a = await make("А", { size: 5 });
    const inv = await invoice(a.id, "Т-77", 100, 120);
    const r = await nachPost(a.id, { action: "paid", invoiceId: inv, paidOn: today(), payNo: "481" });
    expect([r.status, await r.json()]).toEqual([200, { ok: true, qty: 100, balance: 105, invoiceNo: "Т-77" }]);
    const [q] = await pg`select status, paid_on::text as paid_on, pay_no, topup_ledger_id from partner_topup_requests where id = ${inv}`;
    expect(q).toMatchObject({ status: "done", paid_on: today(), pay_no: "481" });
    expect(q!.topup_ledger_id).not.toBeNull();
    const [lg] = await pg`select kind, qty, price_rub::float as price from partner_limit_ledger where partner_id = ${a.id} and kind = 'paid'`;
    expect(lg).toMatchObject({ kind: "paid", qty: 100, price: 120 });
    expect((await pg`select mode from partners where id = ${a.id}`)[0]!.mode).toBe("live");
    expect((await pg`select count(*)::int as n from admin_audit_log where action = 'partner.paid' and partner_id = ${a.id}`)[0]!.n).toBe(1);
    const h = await ledgerJson(a.cookie);
    expect(h.rows[0]).toMatchObject({ kind: "paid", qty: 100, balance: 105 });
  });

  it("«Оплата пришла» дважды по одному счёту — второй раз отказ «уже зачтён», пакет не вырос (двойной клик)", async () => {
    const a = await make("А", { size: 0 });
    const inv = await invoice(a.id, "Т-1", 10, 150);
    const body = { action: "paid", invoiceId: inv, paidOn: today(), payNo: "1" };
    const both = await Promise.all([nachPost(a.id, body), nachPost(a.id, body)]);
    expect(both.map((r) => r.status).sort()).toEqual([200, 409]);
    expect(Number((await pg`select coalesce(sum(qty),0)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(10);
    const again = await nachPost(a.id, body);
    expect([again.status, ((await again.json()) as { error: string }).error]).toEqual([409, "invoice_used"]);
  });

  it("«Оплата пришла»: плохая дата (будущая, раньше счёта, не дата), пустой № платёжки, чужой/несуществующий счёт — отказ без записи", async () => {
    const a = await make("А", { size: 0 });
    const b = await make("Б", { size: 0 });
    const inv = await invoice(a.id, "Т-2", 10, 150, "open", "2026-12-10");
    const foreign = await invoice(b.id, "Т-3", 10, 150);
    const bad = async (body: Record<string, unknown>, id = a.id) => ((await (await nachPost(id, { action: "paid", invoiceId: inv, paidOn: today(), payNo: "5", ...body })).json()) as { error: string }).error;
    expect(await bad({ paidOn: "2999-01-01" })).toBe("bad_date");
    expect(await bad({ paidOn: "2026-12-09" })).toBe("bad_date");
    expect(await bad({ paidOn: "2026-02-30" })).toBe("bad_date");
    expect(await bad({ paidOn: "вчера" })).toBe("bad_date");
    expect(await bad({ payNo: "   " })).toBe("bad_pay_no");
    expect(await bad({ payNo: "9".repeat(41) })).toBe("bad_pay_no");
    expect(await bad({ invoiceId: foreign })).toBe("invoice_not_found");
    expect(await bad({ invoiceId: 99999999 })).toBe("invoice_not_found");
    expect(await bad({}, `${P}net`)).toBe("not_found");
    expect(Number((await pg`select coalesce(sum(qty),0)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(0);
  });

  it("зачесть можно и счёт, который заменили новым («заменён № N»): партнёр оплатил старый", async () => {
    const a = await make("А", { size: 0 });
    const old = await invoice(a.id, "Т-10", 20, 100, "cancelled");
    await invoice(a.id, "Т-11", 30, 100, "open");
    const list = (await (await L.scheta.GET(new Request("https://x.test/api/admin/scheta?filter=all", { headers: { cookie: adminCookie() } }))).json()) as { items: { nomer: string; state: string; replacedBy: string | null }[]; counts: Record<string, number> };
    expect(list.items.map((i) => [i.nomer, i.state, i.replacedBy]).sort()).toEqual([["Т-10", "replaced", "Т-11"], ["Т-11", "open", null]]);
    expect(list.counts).toEqual({ open: 1, paid: 0, all: 2 });
    const r = await nachPost(a.id, { action: "paid", invoiceId: old, paidOn: today(), payNo: "7" });
    expect(r.status).toBe(200);
    expect(Number((await pg`select coalesce(sum(qty),0)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(20);
  });

  it("«Счета»: вкладки «Ждут оплаты / Оплачены / Все»; оплаченный уходит из «Ждут» в «Оплачены» с датой и № платёжки", async () => {
    const a = await make("А", { size: 0 });
    const b = await make("Б", { size: 0 });
    const i1 = await invoice(a.id, "Т-20", 5, 100);
    await invoice(b.id, "Т-21", 6, 100);
    const get = async (f: string) => (await (await L.scheta.GET(new Request(`https://x.test/api/admin/scheta?filter=${f}`, { headers: { cookie: adminCookie() } }))).json()) as
      { items: { nomer: string; state: string; paidOn: string | null; payNo: string | null }[]; counts: Record<string, number> };
    expect((await get("open")).items.map((i) => i.nomer).sort()).toEqual(["Т-20", "Т-21"]);
    await nachPost(a.id, { action: "paid", invoiceId: i1, paidOn: today(), payNo: "55" });
    expect((await get("open")).items.map((i) => i.nomer)).toEqual(["Т-21"]);
    const paid = await get("paid");
    expect(paid.items.map((i) => [i.nomer, i.state, i.paidOn, i.payNo])).toEqual([["Т-20", "paid", today(), "55"]]);
    const all = await get("all");
    expect(all.items.length).toBe(2);
    expect(all.counts).toEqual({ open: 1, paid: 1, all: 2 });
  });

  it("«Корректировка»: новая строка ± N с причиной, старые не меняются; ниже нуля нельзя; причина и число обязательны; в «Истории» партнёра есть, причина — только у админа", async () => {
    const a = await make("А", { size: 10 });
    const before = await pg`select id, kind, qty from partner_limit_ledger where partner_id = ${a.id} order by id`;
    const r = await nachPost(a.id, { action: "adjust", qty: -4, reason: "дубль загрузки по заданию G7xfbL" });
    expect([r.status, await r.json()]).toEqual([200, { ok: true, qty: -4, balance: 6 }]);
    const after = await pg`select id, kind, qty, note from partner_limit_ledger where partner_id = ${a.id} order by id`;
    expect(after.slice(0, before.length).map((x) => [x.id, x.kind, x.qty])).toEqual(before.map((x) => [x.id, x.kind, x.qty]));
    expect(after.at(-1)).toMatchObject({ kind: "adjust", qty: -4, note: "дубль загрузки по заданию G7xfbL" });
    const err = async (body: Record<string, unknown>) => ((await (await nachPost(a.id, { action: "adjust", qty: 1, reason: "причина", ...body })).json()) as { error: string }).error;
    expect(await err({ qty: -7 })).toBe("below_zero");
    expect(await err({ qty: 0 })).toBe("bad_qty");
    expect(await err({ qty: 1.5 })).toBe("bad_qty");
    expect(await err({ qty: 100001 })).toBe("bad_qty");
    expect(await err({ qty: "5" })).toBe("bad_qty");
    expect(await err({ reason: "  " })).toBe("bad_reason");
    expect(await err({ reason: "ab" })).toBe("bad_reason");
    expect(Number((await pg`select coalesce(sum(qty),0)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(6);
    const admin = (await (await nachGet(a.id)).json()) as { ledger: Led };
    expect(admin.ledger.rows[0]).toMatchObject({ label: "Корректировка", qty: -4, balance: 6, basis: "дубль загрузки по заданию G7xfbL" });
    const own = (await (await hist(a.cookie)).json()) as Led;
    expect(own.rows[0]).toMatchObject({ kind: "adjust", qty: -4, balance: 6, basis: "" });
  });

  it("«Начисления»: остаток, куплено (на сумму), ждёт оплаты; Excel с колонками «Основание» и «Кто»", async () => {
    const a = await make("А", { size: 0 });
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${a.id}, 'paid', 100, 120)`;
    await invoice(a.id, "Т-30", 40, 100);
    const j = (await (await nachGet(a.id)).json()) as { summary: { remaining: number; bought: number; boughtRub: number; waiting: number; waitingQty: number; invoices: unknown[] } };
    expect(j.summary).toMatchObject({ remaining: 100, bought: 100, boughtRub: 12000, waiting: 1, waitingQty: 40 });
    expect(j.summary.invoices.length).toBe(1);
    const csv = await (await nachGet(a.id, adminCookie(), "?format=csv")).text();
    expect(csv).toMatch(/Основание/);
    expect(csv).toMatch(/Кто/);
    expect((await nachGet(`${P}net`)).status).toBe(404);
  });

  it("«Админ»: без входа владельца все новые ручки «нет такой» (404), чужой Origin — 403; партнёрская сессия админом не считается", async () => {
    const a = await make("А");
    const i = await invoice(a.id, "Т-40", 5, 100);
    expect((await nachGet(a.id, null)).status).toBe(404);
    expect((await nachGet(a.id, a.cookie)).status).toBe(404);
    expect((await nachPost(a.id, { action: "paid", invoiceId: i, paidOn: today(), payNo: "1" }, null)).status).toBe(404);
    expect((await dostup(a.id, { stopped: true, reason: "тест" }, a.cookie)).status).toBe(404);
    expect((await L.scheta.GET(new Request("https://x.test/api/admin/scheta"))).status).toBe(404);
    const foreign = await L.nach.POST(new Request(`https://evil.example/x`, { method: "POST", headers: { "content-type": "application/json", origin: "https://evil.example", host: "x.test", cookie: adminCookie() }, body: JSON.stringify({ action: "adjust", qty: 1, reason: "xxx" }) }), ctx(a.id));
    expect(foreign.status).toBe(403);
    expect(Number((await pg`select coalesce(sum(qty),0)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(10);
  });

  // ───── 3. «Остановить доступ» ─────

  it("«Остановить доступ»: причина обязательна, кабинет закрыт, загрузка закрыта, готовое по API читается до конца срока; «Вернуть» — всё открывается, остаток прежний", async () => {
    const a = await make("А", { size: 8 });
    const done = await job(a.id);
    const k = L.keys.newApiKey("test");
    await pg`insert into partner_keys (key_hash, partner_id, scopes) values (${k.hash}, ${a.id}, ${["api"]})`;
    const apiVec = () => L.papiVec.GET(new Request("http://app/x", { headers: { authorization: `Bearer ${k.key}` } }), ctx(done));
    expect((await vec(a.cookie, done)).status).toBe(200);
    expect(((await (await dostup(a.id, { stopped: true, reason: "" })).json()) as { error: string }).error).toBe("bad_reason");
    expect((await pg`select stopped from partners where id = ${a.id}`)[0]!.stopped).toBe(false);
    const stop = await dostup(a.id, { stopped: true, reason: "договор расторгнут" });
    expect([stop.status, await stop.json()]).toEqual([200, { ok: true, stopped: true, changed: true }]);
    expect(await pg`select stopped, stop_reason from partners where id = ${a.id}`).toMatchObject([{ stopped: true, stop_reason: "договор расторгнут" }]);
    expect((await vec(a.cookie, done)).status).toBe(200);                                          // Z134 (❓2): остановленный читает готовый чертёж; Р2: читает всё, изменения — 403
    expect((await hist(a.cookie)).status).toBe(200);   // Р2 (28.12): остановленная компания — чтение 200, изменение 403 company_stopped
    expect((await upload(a.cookie)).status).toBe(403);
    expect((await apiVec()).status).toBe(200);                                                     // API читает готовое до конца срока
    const again = await dostup(a.id, { stopped: true, reason: "ещё раз" });
    expect(await again.json()).toEqual({ ok: true, stopped: true, changed: false });
    expect((await pg`select stop_reason from partners where id = ${a.id}`)[0]!.stop_reason).toBe("договор расторгнут");   // повтор не затирает причину
    const back = await dostup(a.id, { stopped: false, reason: "" });
    expect(await back.json()).toEqual({ ok: true, stopped: false, changed: true });
    expect(await pg`select stopped, stop_reason, stopped_at from partners where id = ${a.id}`).toMatchObject([{ stopped: false, stop_reason: null, stopped_at: null }]);
    expect((await vec(a.cookie, done)).status).toBe(200);
    expect(Number((await pg`select coalesce(sum(qty),0)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(8);
    const acts = await pg`select action from admin_audit_log where partner_id = ${a.id} order by id`;
    expect(acts.map((x) => x.action)).toEqual(["partner.stop", "partner.resume"]);
  });

  it("«Остановить доступ»: нет такого партнёра — 404, не логический флаг в теле — отказ", async () => {
    const a = await make("А");
    expect((await dostup(`${P}net`, { stopped: true, reason: "тест" })).status).toBe(404);
    expect((await dostup(a.id, { stopped: "yes", reason: "тест" })).status).toBe(400);
  });

  it("миграции 079–081 повторно применяются без ошибок; «Корректировка» входит в допустимые виды строк журнала", async () => {
    const initDir = path.join(process.cwd(), "db/init");
    for (const f of (await fs.readdir(initDir)).filter((x) => /^(079|080|081)-.*\.sql$/.test(x)).sort()) {
      await pg.begin(async (tx) => {
        await tx`select pg_advisory_xact_lock(2026110999)`;
        await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
      });
    }
    const a = await make("А", { size: 1 });
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, note) values (${a.id}, 'adjust', -1, 'проверка')`;
    await expect(pg`insert into partner_limit_ledger (partner_id, kind, qty) values (${a.id}, 'adjust', 1)`).rejects.toThrow();   // без причины — нельзя и на уровне базы
    await expect(pg`insert into partner_limit_ledger (partner_id, kind, qty, note) values (${a.id}, 'adjust', 0, 'ноль')`).rejects.toThrow();
  });
});
