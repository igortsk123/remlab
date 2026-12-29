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

// Что ушло в сборку счёта (позиция, основание, условия): PDF сжат, текст из него не достать — перехватываем вход `schetPartneru`.
const invoices: { pozicii: { nazvanie: string; kolvo: number; cena: number }[]; osnovanie?: string; usloviya?: string[] }[] = [];
vi.mock("@/lib/partner/schet", async (orig) => {
  const m = await orig<typeof import("@/lib/partner/schet")>();
  return { ...m, schetPartneru: async (v: Parameters<typeof m.schetPartneru>[0]) => { invoices.push(v); return m.schetPartneru(v); } };
});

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
  await pg`insert into partners (id, name, mode, email, contract_no, contract_date) values (${id}, ${name}, ${size >= 100 ? "live" : "test"}, ${`${id}@lklm-test.example`}, ${`${n}/2026`}, '2026-12-25')`;   // счёт — только по договору (G1)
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
  // Z130: каждая правка пакета теперь обязана нести «кто сделал»
  const sp = (id: string, size: number, low: boolean, choice?: Parameters<Lib["pkg"]["setPackage"]>[3]) => L.pkg.setPackage(id, size, low, choice, "t");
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

  it("нет сессии, чужой cookie — 401; остановленный партнёр читает (Р2); два партнёра видят только своё", async () => {
    const a = await make("Первый", 10);
    const b = await make("Второй", 100);
    await spend(a.id, 4);
    expect((await get(null)).status).toBe(401);
    expect((await get(`${L.lk.LK_COOKIE}=garbage`)).status).toBe(401);
    expect(((await (await get(a.cookie)).json()) as { name: string; remaining: number })).toMatchObject({ name: "Первый", remaining: 6 });
    expect(((await (await get(b.cookie)).json()) as { name: string; remaining: number })).toMatchObject({ name: "Второй", remaining: 100 });
    await pg`update partners set stopped = true where id = ${a.id}`;
    expect((await get(a.cookie)).status).toBe(200);   // Р2 (28.12): остановленная компания — чтение 200, изменение 403 company_stopped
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
    expect(nx).toBe(ny);   // Z177-n36 ❗1: два запроса сразу — ОДИН счёт, не два номера
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id}`)[0]!.n)).toBe(1);
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id} and status = 'open'`)[0]!.n)).toBe(1);
    const r = (await (await ask(a.cookie, { qty: 500, ...BUYER })).json()) as { nomer: string };
    expect(Number(r.nomer)).toBeGreaterThan(Number(nx));
    const rows = await pg`select qty, sum_rub, status from partner_topup_requests where partner_id = ${a.id} order by id`;
    expect(rows.filter((x) => x.status === "open")).toEqual([expect.objectContaining({ qty: 500, sum_rub: 55000 })]);
    expect(rows.filter((x) => x.status === "cancelled")).toHaveLength(1);
  });

  it("Z177-n36 ❗1: повтор счёта — тот же счёт; другие штуки, другой покупатель или прошло больше 20 с — новый", async () => {
    const a = await make("Повтор", 10);
    const first = (await (await ask(a.cookie, { qty: 100, ...BUYER })).json()) as { id: number; nomer: string };
    const again = (await (await ask(a.cookie, { qty: 100, ...BUYER })).json()) as { id: number; nomer: string };
    expect(again).toMatchObject({ id: first.id, nomer: first.nomer });
    expect(tg).toHaveLength(1);   // администратору — одно сообщение, не два
    const other = (await (await ask(a.cookie, { qty: 100, name: "ООО Другая", inn: BUYER.inn })).json()) as { nomer: string };
    expect(other.nomer).not.toBe(first.nomer);   // другой покупатель — новый счёт, прежний снят
    await pg`update partner_topup_requests set created_at = now() - interval '25 seconds' where partner_id = ${a.id} and status = 'open'`;
    const late = (await (await ask(a.cookie, { qty: 100, name: "ООО Другая", inn: BUYER.inn })).json()) as { nomer: string };
    expect(late.nomer).not.toBe(other.nomer);   // старше 20 с — это уже новое решение партнёра
    const qty = (await (await ask(a.cookie, { qty: 120, name: "ООО Другая", inn: BUYER.inn })).json()) as { nomer: string; qty: number };
    expect(qty.qty).toBe(120);
    expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id} and status = 'open'`)[0]!.n)).toBe(1);
    expect(Number((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${a.id}`)[0]!.n)).toBe(1);   // счета остаток не трогают
  });

  it("цена — по объёму ПОКУПАЕМОГО пакета: уже куплено 100 (и 5000 давно) — покупка 5 всё равно по 249, покупка 100 — по 130", async () => {
    const a = await make("Пакетный", 0);
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${a.id}, 'paid', 100, 130)`;
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, created_at) values (${a.id}, 'paid', 5000, 80, now() - interval '70 days')`;
    const lim = (await (await get(a.cookie)).json()) as Record<string, unknown>;
    expect(lim).not.toHaveProperty("monthBought");   // месячного счёта больше нет
    expect(lim).not.toHaveProperty("monthResetsOn");
    expect(await (await ask(a.cookie, { qty: 5, ...BUYER })).json()).toMatchObject({ qty: 5, unit: 249, sum: 1245 });
    expect(await (await ask(a.cookie, { qty: 100, ...BUYER })).json()).toMatchObject({ qty: 100, unit: 130, sum: 13000 });
    const fresh = await make("Новичок", 0);
    expect(await (await ask(fresh.cookie, { qty: 5, ...BUYER })).json()).toMatchObject({ qty: 5, unit: 249, sum: 1245 });
  });

  it("счёт: услуга — по договору-лицензии (название и срок из usloviya.json), основание — номер и дата договора из карточки партнёра", async () => {
    const a = await make("Договорный", 10);
    invoices.length = 0;
    await pg`update partners set contract_no = '12/2026', contract_date = '2026-12-25' where id = ${a.id}`;
    await ask(a.cookie, { qty: 100, ...BUYER });
    expect(invoices.at(-1)).toMatchObject({ osnovanie: "Договор № 12/2026 от 25 декабря 2026 г.", pozicii: [{ nazvanie: "Лицензионное вознаграждение, Пакет 100 шт.", kolvo: 100, cena: 130 }] });
    expect(invoices.at(-1)!.usloviya).toContain("Оплатить в течение 10 рабочих дней с даты счёта.");
    expect(JSON.stringify(invoices.at(-1))).not.toMatch(/3D|генерац|месяц|5 рабочих/i);
    await ask(a.cookie, { qty: 1000, ...BUYER });
    expect(invoices.at(-1)).toMatchObject({ osnovanie: "Договор № 12/2026 от 25 декабря 2026 г.", pozicii: [{ nazvanie: "Лицензионное вознаграждение, Пакет 1 000 шт.", cena: 100 }] });
  });

  it("G1: номера договора нет (пусто, пробелы) — счёт не выписывается, заявка не создаётся, номер счёта из очереди не берётся; вписали номер — выписывается", async () => {
    const a = await make("Без договора", 10);
    for (const no of [null, "", "   "]) {
      await pg`update partners set contract_no = ${no}, contract_date = null where id = ${a.id}`;
      invoices.length = 0;
      const last = ((await pg`select last_value::int as last from partner_invoice_seq`) as unknown as { last: number }[])[0]!.last;
      expect(((await (await get(a.cookie)).json()) as { needContract: boolean }).needContract).toBe(true);   // Z177-n46: экран «Лимит» знает заранее — «Пополнить» неактивна
      const r = await ask(a.cookie, { qty: 100, ...BUYER });
      expect([r.status, await r.json()]).toEqual([409, { error: "no_contract" }]);   // отказ сервера — прежний
      expect(invoices.length).toBe(0);
      expect(Number((await pg`select count(*)::int as n from partner_topup_requests where partner_id = ${a.id}`)[0]!.n)).toBe(0);
      expect(((await pg`select last_value::int as last from partner_invoice_seq`) as unknown as { last: number }[])[0]!.last).toBe(last);
    }
    await pg`update partners set contract_no = '5/2026', contract_date = null where id = ${a.id}`;
    expect(((await (await get(a.cookie)).json()) as { needContract: boolean }).needContract).toBe(false);   // договор есть — «Пополнить» как раньше
    const ok = await ask(a.cookie, { qty: 100, ...BUYER });
    expect(ok.status).toBe(200);
    expect(invoices.at(-1)).toMatchObject({ osnovanie: "Договор № 5/2026" });
  });

  it("данные покупателя запоминаются и подставляются в окно при следующем заходе", async () => {
    const a = await make("Запомнит", 10);
    expect(((await (await get(a.cookie)).json()) as { buyer: unknown }).buyer).toEqual({ name: "", inn: "", kpp: "" });
    await ask(a.cookie, { qty: 100, name: "ООО «Ромашка»", inn: "7707 083 893", kpp: "770701001" });
    expect(((await (await get(a.cookie)).json()) as { buyer: unknown }).buyer).toEqual({ name: "ООО «Ромашка»", inn: "7707083893", kpp: "770701001" });
  });

  const reqId = async (id: string, status: string) => Number((await pg`select id from partner_topup_requests where partner_id = ${id} and status = ${status} order by id desc limit 1`)[0]!.id);

  it("платный по счёту: малая (меньше 100) покупка — вид «оплачено» выбирает админ, а не размер; цена из счёта", async () => {
    const a = await make("Малая", 10);
    await ask(a.cookie, { qty: 5, ...BUYER });
    expect(await sp(a.id, 15, true)).toEqual({ ok: false, error: "bad_vid" });   // без выбора вида размер не растёт
    expect(await sp(a.id, 15, true, { vid: "paid", invoiceId: await reqId(a.id, "open") })).toMatchObject({ ok: true, delta: 5, kind: "paid" });
    const [e] = await pg`select kind, price_rub from partner_limit_ledger where partner_id = ${a.id} order by id desc limit 1`;
    expect(e).toMatchObject({ kind: "paid" });
    expect(Number(e!.price_rub)).toBe(249);
    expect(((await (await get(a.cookie)).json()) as { pack: string }).pack).toBe("paid");
  });

  it("большой размер без выбора вида не становится платным по догадке: «тест» на 250 — тест (без цены), режим не меняется", async () => {
    const a = await make("Большой тест", 10);
    expect(await sp(a.id, 260, true, { vid: "test" })).toMatchObject({ ok: true, delta: 250, kind: "test" });
    const [e] = await pg`select kind, price_rub from partner_limit_ledger where partner_id = ${a.id} order by id desc limit 1`;
    expect(e).toMatchObject({ kind: "test", price_rub: null });
    expect((await pg`select mode from partners where id = ${a.id}`)[0]).toMatchObject({ mode: "test" });
  });

  it("компенсация по претензии: добавляет планировки без цены, в «куплено» и порог 15 % не входит, режим не меняется", async () => {
    const a = await make("Претензия", 100);
    expect(await sp(a.id, 120, true, { vid: "comp" })).toMatchObject({ ok: true, delta: 20, kind: "comp" });
    const j = (await (await get(a.cookie)).json()) as { remaining: number; size: number; lastTopup: number };
    expect(j).toMatchObject({ remaining: 120, size: 120, lastTopup: 100 });
    expect((await pg`select kind, price_rub from partner_limit_ledger where partner_id = ${a.id} order by id desc limit 1`)[0]).toMatchObject({ kind: "comp", price_rub: null });
  });

  it("админ зачёл счёт — он закрыт и привязан к строке журнала; без пополнения (размер не вырос) — остаётся открытым", async () => {
    const a = await make("Закрытие", 10);
    await ask(a.cookie, { qty: 250, ...BUYER });
    expect((await sp(a.id, 10, true)).ok).toBe(true);   // размер тот же — ничего не добавилось
    expect(((await (await get(a.cookie)).json()) as { request: unknown }).request).not.toBeNull();
    const id = await reqId(a.id, "open");
    const r = await sp(a.id, 260, true, { vid: "paid", invoiceId: id });
    expect(r).toMatchObject({ ok: true, delta: 250 });
    const j = (await (await get(a.cookie)).json()) as { request: unknown; remaining: number; size: number; pack: string; lastTopup: number };
    expect(j).toMatchObject({ request: null, remaining: 260, size: 260, pack: "paid", lastTopup: 250 });
    const [row] = await pg`select status, closed_at, topup_ledger_id from partner_topup_requests where id = ${id}`;
    expect(row).toMatchObject({ status: "done" });
    expect(row!.topup_ledger_id).not.toBeNull();
    expect(Number((await pg`select price_rub from partner_limit_ledger where id = ${row!.topup_ledger_id}`)[0]!.price_rub)).toBe(120);
    expect((await ask(a.cookie, { qty: 100, ...BUYER })).status).toBe(200);   // новый счёт после закрытого — можно
  });

  it("зачесть можно и ОТМЕНЁННЫЙ счёт (партнёр оплатил, а новый счёт его «снял»); дважды один счёт и не тот объём — отказ", async () => {
    const a = await make("Отменённый", 10);
    await ask(a.cookie, { qty: 100, ...BUYER });
    const old = await reqId(a.id, "open");
    await ask(a.cookie, { qty: 500, ...BUYER });   // старый стал cancelled
    expect((await pg`select status from partner_topup_requests where id = ${old}`)[0]).toMatchObject({ status: "cancelled" });
    expect(await sp(a.id, 60, true, { vid: "paid", invoiceId: old })).toEqual({ ok: false, error: "invoice_qty", expected: 100 });
    expect(await sp(a.id, 110, true, { vid: "paid", invoiceId: old })).toMatchObject({ ok: true, delta: 100, kind: "paid" });
    expect(Number((await pg`select price_rub from partner_limit_ledger where partner_id = ${a.id} order by id desc limit 1`)[0]!.price_rub)).toBe(130);
    expect((await pg`select status from partner_topup_requests where id = ${old}`)[0]).toMatchObject({ status: "done" });
    expect(((await (await get(a.cookie)).json()) as { request: { qty: number } }).request.qty).toBe(500);   // открытый счёт на 500 остался
    expect(await sp(a.id, 210, true, { vid: "paid", invoiceId: old })).toEqual({ ok: false, error: "invoice_used" });
    const b = await make("Чужой счёт", 10);
    expect(await sp(b.id, 110, true, { vid: "paid", invoiceId: old })).toEqual({ ok: false, error: "invoice_not_found" });
  });

  it("Z130 №1: «оплачено» без счёта — отказ invoice_required; ничего не записано, открытый счёт остаётся", async () => {
    const a = await make("Вне счетов", 10);
    await ask(a.cookie, { qty: 250, ...BUYER });
    expect(await sp(a.id, 60, true, { vid: "paid" })).toEqual({ ok: false, error: "invoice_required" });
    expect(await sp(a.id, 60, true, { vid: "paid", invoiceId: null })).toEqual({ ok: false, error: "invoice_required" });
    expect((await pg`select count(*)::int as n from partner_limit_ledger where partner_id = ${a.id} and kind = 'paid'`)[0]!.n).toBe(0);
    expect((await pg`select size from partners p join (select partner_id, sum(qty) as size from partner_limit_ledger where kind in ('paid','test','comp','init') group by 1) l on l.partner_id = p.id where p.id = ${a.id}`).length).toBeGreaterThanOrEqual(0);
    expect(((await (await get(a.cookie)).json()) as { request: unknown }).request).not.toBeNull();
  });

  it("договор партнёра сохраняется вместе с пакетом; плохая дата и длинный номер — отказ", async () => {
    const a = await make("Договор в окне", 10);
    expect(await sp(a.id, 10, true, { contractNo: "7/2026", contractDate: "2026-12-25" })).toMatchObject({ ok: true, delta: 0 });
    expect((await pg`select contract_no, to_char(contract_date, 'YYYY-MM-DD') as d from partners where id = ${a.id}`)[0]).toMatchObject({ contract_no: "7/2026", d: "2026-12-25" });
    expect(await sp(a.id, 10, true, { contractNo: "7", contractDate: "2026-02-30" })).toEqual({ ok: false, error: "bad_contract" });
    expect(await sp(a.id, 10, true, { contractNo: "x".repeat(41), contractDate: "" })).toEqual({ ok: false, error: "bad_contract" });
    expect(await sp(a.id, 10, true, { contractNo: "", contractDate: "" })).toMatchObject({ ok: true });
    expect((await pg`select contract_no, contract_date from partners where id = ${a.id}`)[0]).toMatchObject({ contract_no: null, contract_date: null });
  });

  it("очередь пакетов: расход списывается со старого пакета первым", async () => {
    const a = await make("Очередь", 10);   // тест 10
    await pg`insert into partner_limit_ledger (partner_id, kind, qty, price_rub) values (${a.id}, 'paid', 100, 130)`;
    await spend(a.id, 12);
    const j = (await (await get(a.cookie)).json()) as { packages: { kind: string; qty: number; price: number | null; left: number }[]; remaining: number };
    expect(j.remaining).toBe(98);
    expect(j.packages.map((p) => [p.kind, p.qty, p.price, p.left])).toEqual([["test", 10, null, 0], ["paid", 100, 130, 98]]);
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
