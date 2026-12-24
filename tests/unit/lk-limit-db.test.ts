import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// «Лимит» кабинета партнёра на НАСТОЯЩЕЙ Postgres (T-20261223-lk-dizajn, шаг 2): остаток из журнала, 14 дней, заявка на пополнение.
// Партнёр видит только своё; заявка одна открытая; админ пополнил пакет — заявка закрыта. Только при TEST_DATABASE_URL.

const tg: string[] = [];
vi.mock("@/lib/leads/tg", () => ({
  ADMIN_TG_TOKEN: () => "t",
  ADMIN_TG_CHAT: () => "1",
  tgSend: async (_t: string, _c: string, text: string) => {
    tg.push(text);
    return { message_id: 1 };
  },
}));

const URL = process.env.TEST_DATABASE_URL;
const OWN = "o".repeat(40);
const P = "lklm-";

type Lib = {
  limit: typeof import("@/app/api/lk/limit/route");
  request: typeof import("@/app/api/lk/limit/request/route");
  invoice: typeof import("@/app/api/lk/limit/invoice/[id]/route");
  lk: typeof import("@/lib/lk/session");
  pkg: typeof import("@/lib/admin/package");
};
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;

const ip = () => `203.0.113.${1 + Math.floor(Math.random() * 250)}`;
const get = (cookie: string | null) => L.limit.GET(new Request("https://x.test/api/lk/limit", { headers: cookie ? { cookie } : {} }));
const ask = (cookie: string | null, body: unknown, extra: Record<string, string> = {}) =>
  L.request.POST(new Request("https://x.test/api/lk/limit/request", { method: "POST", headers: { "content-type": "application/json", "x-forwarded-for": ip(), ...(cookie ? { cookie } : {}), ...extra }, body: JSON.stringify(body) }));

const BUYER = { name: "ИП Шубина Ю. А.", inn: "420221376189" };
const dl = (cookie: string | null, id: number | string) =>
  L.invoice.GET(new Request(`https://x.test/api/lk/limit/invoice/${id}`, { headers: cookie ? { cookie } : {} }), { params: Promise.resolve({ id: String(id) }) });

/** Партнёр с пакетом `size`, сотрудником и cookie входа. */
async function make(name: string, size: number): Promise<{ id: string; cookie: string }> {
  const id = `${P}${Date.now().toString(36)}${++n}`;   // счётчик частоты живёт в базе — у каждого прогона свои партнёры
  await pg`insert into partners (id, name, mode, email) values (${id}, ${name}, ${size >= 100 ? "live" : "test"}, ${`${id}@lklm-test.example`})`;
  if (size > 0) await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${id}, ${size >= 100 ? "paid" : "test"}, ${size}, ${size >= 100 ? 130 : null})`;
  const [s] = await pg`insert into partner_staff (partner_id, email, role) values (${id}, ${`${id}@lklm-test.example`}, 'admin') returning id`;
  return { id, cookie: `${L.lk.LK_COOKIE}=${L.lk.signLkToken(Number(s!.id), Date.now())!}` };
}
const spend = async (id: string, k: number, daysAgo = 0) => {
  for (let i = 0; i < k; i++) {
    const job = `${id}-job-${Math.random().toString(36).slice(2)}`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id, created_at) values (${id}, 'reserve', -1, ${job}, now() - ${daysAgo + " days"}::interval)`;
  }
};

describe.skipIf(!URL)("кабинет партнёра: лимит и заявка (real postgres)", () => {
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
      limit: await import("@/app/api/lk/limit/route"),
      request: await import("@/app/api/lk/limit/request/route"),
      invoice: await import("@/app/api/lk/limit/invoice/[id]/route"),
      lk: await import("@/lib/lk/session"),
      pkg: await import("@/lib/admin/package"),
    };
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from partner_topup_requests where partner_id like ${P + "%"}`;
    await pg`delete from partner_staff where partner_id like ${P + "%"}`;
    await pg`delete from partner_limit_ledger where partner_id like ${P + "%"}`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
    tg.length = 0;
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("7 из 10: остаток из журнала, тестовый пакет, норма, порог письма 1; чужих данных и почты в ответе нет", async () => {
    const a = await make("Квартиры 24", 10);
    await spend(a.id, 3);
    const r = await get(a.cookie);
    expect(r.status).toBe(200);
    const txt = await r.text();
    const j = JSON.parse(txt);
    expect(j).toMatchObject({ name: "Квартиры 24", size: 10, remaining: 7, pack: "test", state: "active", lastTopup: 10, lowAt: 1, lowMail: true, mailSent: false, request: null });
    expect(txt).not.toContain("lklm-test.example");
    expect(j.days).toHaveLength(14);
    expect(j.days.at(-1).n).toBe(3);
    expect(j.days.slice(0, 13).every((x: { n: number }) => x.n === 0)).toBe(true);
  });

  it("1 из 10 — «мало», 0 из 10 — «лимит истёк»; возврат (refund) возвращает остаток", async () => {
    const a = await make("Мало", 10);
    await spend(a.id, 9);
    expect(((await (await get(a.cookie)).json()) as { state: string; remaining: number }).state).toBe("low");
    await spend(a.id, 1);
    const out = (await (await get(a.cookie)).json()) as { state: string; remaining: number };
    expect(out).toMatchObject({ state: "exhausted", remaining: 0 });
    const [job] = await pg`select job_id from partner_limit_ledger where partner_id = ${a.id} and kind = 'reserve' limit 1`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${a.id}, 'refund', 1, ${job!.job_id})`;
    expect(((await (await get(a.cookie)).json()) as { remaining: number; state: string })).toMatchObject({ remaining: 1, state: "low" });
  });

  it("14 дней: вчерашние и позавчерашние в своих днях; старше 14 дней в окно не входят; платный пакет — «paid»", async () => {
    const a = await make("Дни", 250);
    await spend(a.id, 2, 1);
    await spend(a.id, 5, 13);
    await spend(a.id, 4, 20);
    const j = (await (await get(a.cookie)).json()) as { pack: string; days: { n: number }[]; remaining: number };
    expect(j.pack).toBe("paid");
    expect(j.days).toHaveLength(14);
    expect(j.days[12]!.n).toBe(2);
    expect(j.days[0]!.n).toBe(5);
    expect(j.days.reduce((s, x) => s + x.n, 0)).toBe(7);
    expect(j.remaining).toBe(250 - 11);
  });

  it("нет сессии, чужой cookie, остановленный партнёр — 401; два партнёра видят только своё", async () => {
    const a = await make("Первый", 10);
    const b = await make("Второй", 100);
    await spend(a.id, 4);
    expect((await get(null)).status).toBe(401);
    expect((await get(`${L.lk.LK_COOKIE}=garbage`)).status).toBe(401);
    expect(((await (await get(a.cookie)).json()) as { name: string; remaining: number })).toMatchObject({ name: "Первый", remaining: 6 });
    expect(((await (await get(b.cookie)).json()) as { name: string; remaining: number })).toMatchObject({ name: "Второй", remaining: 100 });
    await pg`update partners set stopped = true where id = ${a.id}`;
    expect((await get(a.cookie)).status).toBe(401);
  });

  it("«Пополнить»: 250 × 120 = 30 000 считает сервер и сразу выставляет счёт; админу — сообщение с номером и расчётом; на экране — открытый счёт", async () => {
    const a = await make("Заявщик", 10);
    const r = await ask(a.cookie, { qty: 250, ...BUYER });
    expect(r.status).toBe(200);
    const j0 = (await r.json()) as { ok: boolean; id: number; nomer: string; qty: number; sum: number; unit: number };
    expect(j0).toMatchObject({ ok: true, qty: 250, sum: 30000, unit: 120 });
    expect(j0.nomer).toMatch(/^\d+$/);
    const [row] = await pg`select qty, unit_rub, sum_rub, status, staff_id, invoice_no, invoice_date::text as d, buyer, length(invoice_pdf) as len from partner_topup_requests where partner_id = ${a.id}`;
    expect(row).toMatchObject({ qty: 250, unit_rub: 120, sum_rub: 30000, status: "open", invoice_no: j0.nomer });
    expect(row!.staff_id).not.toBeNull();
    expect(row!.buyer).toEqual({ name: BUYER.name, inn: BUYER.inn, kpp: "" });
    expect(Number(row!.len)).toBeGreaterThan(5000);
    await vi.waitFor(() => expect(tg).toHaveLength(1));
    expect(tg[0]).toContain("Заявщик");
    expect(tg[0]).toContain(j0.nomer);
    expect(tg[0]).toMatch(/250\s+планировок × 120 ₽ = 30\s000 ₽/);
    const j = (await (await get(a.cookie)).json()) as { request: { id: number; qty: number; sum: number; unit: number; nomer: string } | null; remaining: number };
    expect(j.request).toMatchObject({ id: j0.id, qty: 250, sum: 30000, unit: 120, nomer: j0.nomer });
    expect(j.remaining).toBe(10);   // счёт остаток не трогает: планировки — после оплаты
    expect(Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${a.id} and kind in ('test','paid')`)[0]!.n)).toBe(1);
  });

  it("счёт — настоящий PDF: скачивается только своим партнёром; чужой, несуществующий, без сессии — 404/401", async () => {
    const a = await make("Скачивает", 10);
    const b = await make("Посторонний", 10);
    const { id } = (await (await ask(a.cookie, { qty: 100, ...BUYER })).json()) as { id: number };
    const r = await dl(a.cookie, id);
    expect(r.status).toBe(200);
    expect(r.headers.get("content-type")).toBe("application/pdf");
    expect(r.headers.get("content-disposition")).toMatch(/^attachment; filename="schet-\d+\.pdf"; filename\*=UTF-8''/);
    expect(r.headers.get("cache-control")).toBe("no-store");
    const bytes = Buffer.from(await r.arrayBuffer());
    expect(bytes.subarray(0, 5).toString()).toBe("%PDF-");
    expect(bytes.length).toBeGreaterThan(5000);
    expect((await dl(b.cookie, id)).status).toBe(404);
    expect((await dl(a.cookie, id + 100000)).status).toBe(404);
    expect((await dl(a.cookie, "abc")).status).toBe(404);
    expect((await dl(null, id)).status).toBe(401);
  });

  it("сумма с экрана серверу не нужна: нужны штуки и покупатель; не число, ноль, дробь, больше предела, кривой ИНН — 400, счёта нет", async () => {
    const a = await make("Кривые", 10);
    for (const bad of [{ qty: "250" }, { qty: 0 }, { qty: -5 }, { qty: 1.5 }, { qty: 100001 }, { qty: null }, {}, { sum: 1 }]) expect((await ask(a.cookie, { ...BUYER, ...bad })).status).toBe(400);
    const noBuyer = await ask(a.cookie, { qty: 100 });
    expect(noBuyer.status).toBe(400);
    expect(await noBuyer.json()).toEqual({ error: "bad_name" });
    expect(await (await ask(a.cookie, { qty: 100, name: "ИП Шубина", inn: "420221376180" })).json()).toEqual({ error: "bad_inn" });
    expect(await (await ask(a.cookie, { qty: 100, name: "ИП Шубина", inn: BUYER.inn, kpp: "770701001" })).json()).toEqual({ error: "bad_kpp" });
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id}`)[0]!.n)).toBe(0);
    expect(tg).toHaveLength(0);
  });

  it("новый счёт снимает прежний неоплаченный: открытый один (прежний — «cancelled»), номера растут; двойной клик — один открытый", async () => {
    const a = await make("Дважды", 10);
    const [x, y] = await Promise.all([ask(a.cookie, { qty: 100, ...BUYER }), ask(a.cookie, { qty: 100, ...BUYER })]);
    const nx = ((await x.json()) as { nomer: string }).nomer;
    const ny = ((await y.json()) as { nomer: string }).nomer;
    expect(nx).not.toBe(ny);
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id} and status = 'open'`)[0]!.n)).toBe(1);
    const r = (await (await ask(a.cookie, { qty: 500, ...BUYER })).json()) as { nomer: string };
    expect(Number(r.nomer)).toBeGreaterThan(Math.max(Number(nx), Number(ny)));
    const rows = await pg`select qty, sum_rub, status from partner_topup_requests where partner_id = ${a.id} order by id`;
    expect(rows.filter((x) => x.status === "open")).toEqual([expect.objectContaining({ qty: 500, sum_rub: 55000 })]);
    expect(rows.filter((x) => x.status === "cancelled")).toHaveLength(2);
  });

  it("месячная сетка: 100 уже куплено в этом месяце → покупка 5 стоит по 130, а не 249; прошлого месяца не касается", async () => {
    const a = await make("Месячный", 0);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${a.id}, 'paid', 100, 130)`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, created_at) values (${a.id}, 'paid', 5000, 80, now() - interval '70 days')`;
    const lim = (await (await get(a.cookie)).json()) as { monthBought: number; monthResetsOn: string };
    expect(lim.monthBought).toBe(100);   // 70-дневной давности покупка в месяц не входит
    expect(lim.monthResetsOn).toMatch(/^\d{4}-\d{2}-01$/);
    const r = await ask(a.cookie, { qty: 5, ...BUYER });
    expect(await r.json()).toMatchObject({ qty: 5, unit: 130, sum: 650 });
    const fresh = await make("Новичок", 0);
    expect(await (await ask(fresh.cookie, { qty: 5, ...BUYER })).json()).toMatchObject({ qty: 5, unit: 249, sum: 1245 });
  });

  it("данные покупателя запоминаются и подставляются в окно при следующем заходе", async () => {
    const a = await make("Запомнит", 10);
    expect(((await (await get(a.cookie)).json()) as { buyer: unknown }).buyer).toEqual({ name: "", inn: "", kpp: "" });
    await ask(a.cookie, { qty: 100, name: "ООО «Ромашка»", inn: "7707 083 893", kpp: "770701001" });
    expect(((await (await get(a.cookie)).json()) as { buyer: unknown }).buyer).toEqual({ name: "ООО «Ромашка»", inn: "7707083893", kpp: "770701001" });
  });

  it("платный — как только была оплата: даже малая (меньше 100) покупка по счёту делает пакет «paid»", async () => {
    const a = await make("Малая", 10);
    await ask(a.cookie, { qty: 5, ...BUYER });
    expect(await L.pkg.setPackage(a.id, 15, true)).toMatchObject({ ok: true, delta: 5 });
    const [e] = await pg`select kind, price_rub from partner_limit_ledger where partner_id = ${a.id} order by id desc limit 1`;
    expect(e).toMatchObject({ kind: "paid" });
    expect(Number(e!.price_rub)).toBe(249);   // цена — из счёта, не из «размер пакета 15»
    expect(((await (await get(a.cookie)).json()) as { pack: string }).pack).toBe("paid");
  });

  it("админ пополнил пакет — счёт закрыт и с экрана пропал; без пополнения (размер не вырос) — остаётся", async () => {
    const a = await make("Закрытие", 10);
    await ask(a.cookie, { qty: 250, ...BUYER });
    expect((await L.pkg.setPackage(a.id, 10, true)).ok).toBe(true);   // размер тот же — ничего не добавилось
    expect(((await (await get(a.cookie)).json()) as { request: unknown }).request).not.toBeNull();
    const r = await L.pkg.setPackage(a.id, 260, true);
    expect(r).toMatchObject({ ok: true, delta: 250 });
    const j = (await (await get(a.cookie)).json()) as { request: unknown; remaining: number; size: number; pack: string; lastTopup: number };
    expect(j).toMatchObject({ request: null, remaining: 260, size: 260, pack: "paid", lastTopup: 250 });
    expect((await pg`select status, closed_at from partner_topup_requests where partner_id = ${a.id}`)[0]).toMatchObject({ status: "done" });
    expect((await ask(a.cookie, { qty: 100, ...BUYER })).status).toBe(200);   // новый счёт после закрытого — можно
  });

  it("счёт чужого партнёра не мешает и не виден; нет сессии — 401, чужой Origin — 403, счёт не создаётся", async () => {
    const a = await make("Свой", 10);
    const b = await make("Чужой", 10);
    await ask(b.cookie, { qty: 100, ...BUYER });
    expect(((await (await get(a.cookie)).json()) as { request: unknown }).request).toBeNull();
    expect((await ask(null, { qty: 100, ...BUYER })).status).toBe(401);
    expect((await ask(a.cookie, { qty: 100, ...BUYER }, { origin: "https://evil.example" })).status).toBe(403);
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id}`)[0]!.n)).toBe(0);
  });

  it("частота: шестой счёт за 10 минут — 429 с Retry-After", async () => {
    const a = await make("Частый", 10);
    for (let i = 0; i < 5; i++) expect((await ask(a.cookie, { qty: 100 + i, ...BUYER })).status).toBe(200);
    const r = await ask(a.cookie, { qty: 300, ...BUYER });
    expect(r.status).toBe(429);
    expect(Number(r.headers.get("retry-after"))).toBeGreaterThan(0);
  });

  it("партнёр без пакета: размер 0, остаток 0 — экран показывает «пакет ещё не выдан»", async () => {
    const a = await make("Пустой", 0);
    expect(((await (await get(a.cookie)).json()) as { size: number; remaining: number; state: string })).toMatchObject({ size: 0, remaining: 0, state: "exhausted" });
  });
});
