import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4012 (план Астры №960, «Деньги и исправления журнала»): повторная выписка банка не создаёт повторное зачисление.
// Ключ платежа — номер платёжного поручения, его дата и ИНН плательщика (уникальный индекс); повтор того же файла, той же строки внутри файла,
// одновременная загрузка и загрузка после ручного разбора — ни одна не меняет ни книгу зачислений (`partner_limit_ledger`), ни аванс, ни сумму на счёте,
// ни журнал «Админа», ни письма клиенту. На НАСТОЯЩЕЙ Postgres, только при TEST_DATABASE_URL (пустая база; см. охранник ниже).
// Ожидаемые числа — литералы из цен сетки (250 шт. по 120 ₽ = 30 000 ₽, 100 шт. по 130 ₽ = 13 000 ₽), не вычисленные кодом проверяемой функции.

const URL = process.env.TEST_DATABASE_URL;
const P = "bk4012-";
const DOC = "Z4012-";
const ACTOR = "z4012-повтор";
const OUR_INN = "420221376189";
const at = (d: string, h = 12) => new Date(`${d}T${String(h).padStart(2, "0")}:00:00+03:00`);

type Repo = typeof import("@/lib/subscription/repo");
type Pay = typeof import("@/lib/subscription/repo-pay");
let R: Repo;
let Y: Pay;
let pg: ReturnType<typeof postgresT>;
let dbLock: TrialDbLock | undefined;
let n = 0;
let mails: { to: string; subject: string; text: string }[] = [];
const send = async (to: string, subject: string, text: string) => { mails.push({ to, subject, text }); return true; };

const innOf = new Map<string, string>();
async function partner(): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  const inn = `77${String(Date.now() % 1_000_000).padStart(6, "0")}${String(n).padStart(2, "0")}`;
  await pg`insert into partners (id, name, mode, email, legal_name, inn, contract_no, contract_date) values (${id}, ${"Этажи " + id}, 'live', ${id + "@x.test"}, ${"ООО «Этажи»"}, ${inn}, ${"ЭТ-1/26"}, ${"2026-12-20"})`;
  innOf.set(id, inn);
  return id;
}

const paidQty = async (id: string): Promise<number> => Number((await pg`select coalesce(sum(qty), 0) as n from partner_limit_ledger where partner_id = ${id} and kind = 'paid'`)[0]!.n);
const paidRows = async (id: string): Promise<number> => Number((await pg`select count(*) as n from partner_limit_ledger where partner_id = ${id} and kind = 'paid'`)[0]!.n);
const advance = async (id: string): Promise<number> => Number((await pg`select coalesce(sum(amount_kop), 0) as n from partner_advance where partner_id = ${id}`)[0]!.n);
const advanceRows = async (id: string): Promise<number> => Number((await pg`select count(*) as n from partner_advance where partner_id = ${id} and kind = 'in'`)[0]!.n);
const invoices = (id: string) => pg`select id, invoice_no, status, sum_kop::int as sum, paid_kop::int as paid, credited_qty from partner_sub_invoices where partner_id = ${id} order by id`;
const payments = () => pg`select doc_no, status, how, partner_id, invoice_id from partner_bank_payments where doc_no like ${DOC + "%"} order by id`;
const statementRows = async (id: string): Promise<number> => Number((await pg`select count(*) as n from admin_audit_log where partner_id = ${id} and action = 'subscription.statement'`)[0]!.n);

/** Подписка, поданная и подтверждённая. */
async function sub(pid: string, qty: number): Promise<void> {
  const r = await R.requestSubscription({ partnerId: pid, qty, day: 15, firstMonth: "2027-02", invoiceEmail: `${pid}@buh.test`, source: "admin", now: at("2027-01-20") });
  if (!r.ok) throw new Error(`request ${r.error}`);
  const c = await R.confirmSubscription(r.id, { now: at("2027-01-20"), send });
  if (!c.ok) throw new Error(`confirm ${c.error}`);
}

/** Выписка 1С (Windows-1251, как из клиент-банка): входящие платёжки нам. */
type Doc = { no: string; date: string; sum: string; inn: string; purpose: string };
function statement(docs: Doc[]): Buffer {
  const text = ["1CClientBankExchange", "ВерсияФормата=1.03", "Кодировка=Windows", "Отправитель=Банк", "СекцияРасчСчет", "РасчСчет=40802810000000000000", "КонецРасчСчет"]
    .concat(docs.flatMap((d) => ["СекцияДокумент=Платежное поручение", `Номер=${DOC}${d.no}`, `Дата=${d.date}`, `Сумма=${d.sum}`, `ПлательщикИНН=${d.inn}`, "Плательщик1=ООО Этажи", `ПолучательИНН=${OUR_INN}`, `НазначениеПлатежа=${d.purpose}`, "КонецДокумента"]))
    .concat(["КонецФайла"]).join("\r\n");
  const map = new Map<string, number>();
  const dec = new TextDecoder("windows-1251");
  for (let b = 0x80; b <= 0xff; b++) map.set(dec.decode(Uint8Array.of(b)), b);
  const out: number[] = [];
  for (const ch of text) out.push(ch.charCodeAt(0) < 0x80 ? ch.charCodeAt(0) : (map.get(ch) ?? 0x3f));
  return Buffer.from(out);
}
const load = (docs: Doc[]) => Y.importStatement(statement(docs), { ourInn: OUR_INN, actor: ACTOR, send });

/** Партнёр с подпиской на qty шт. и открытым счётом за февраль; возвращает номер счёта. */
async function withInvoice(qty: number): Promise<{ pid: string; no: string; inn: string }> {
  const pid = await partner();
  await sub(pid, qty);
  await R.runSubscriptions({ now: at("2027-02-15"), send });
  const [i] = await invoices(pid);
  mails = [];                                                                // письма самой подписки (подтверждение, счёт) не считаем
  return { pid, no: String(i!.invoice_no), inn: innOf.get(pid)! };
}

describe.skipIf(!URL)("подписка: повторная выписка банка не создаёт повторное зачисление (real postgres)", () => {
  beforeAll(async () => {
    // охранник: только пустая локальная база — тест пишет и стирает строки в денежных таблицах
    const host = new globalThis.URL(URL!).hostname;
    if (!["127.0.0.1", "localhost", "::1", "[::1]"].includes(host) || process.env.NODE_ENV === "production") throw new Error("Z4012: TEST_DATABASE_URL только локальная");
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    R = await import("@/lib/subscription/repo");
    Y = await import("@/lib/subscription/repo-pay");
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    const own = pg`select id from partners where id like ${P + "%"}`;
    await pg`delete from partner_advance where partner_id in (${own})`;
    await pg`delete from partner_bank_payments where partner_id in (${own}) or doc_no like ${DOC + "%"}`;
    await pg`delete from partner_sub_invoices where partner_id in (${own})`;
    await pg`delete from partner_subscription_changes where subscription_id in (select id from partner_subscriptions where partner_id in (${own}))`;
    await pg`delete from partner_subscriptions where partner_id in (${own})`;
    await pg`delete from partner_topup_requests where partner_id in (${own})`;
    await pg`delete from partner_limit_ledger where partner_id in (${own})`;
    await pg`delete from admin_audit_log where partner_id like ${P + "%"} or actor = ${ACTOR}`;
    await pg`delete from partners where id like ${P + "%"}`;
    mails = [];
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("оплата по номеру счёта: три загрузки одного файла — Пакет зачислен один раз; книга, счёт, платёж и журнал не меняются", async () => {
    const { pid, no, inn } = await withInvoice(250);
    const file: Doc[] = [{ no: "1", date: "16.02.2027", sum: "30000.00", inn, purpose: `Оплата по счёту № ${no} от 15.02.2027` }];
    expect(await load(file)).toMatchObject({ total: 1, matched: 1, duplicates: 0, waiting: 0, unmatched: 0 });
    expect(await paidQty(pid)).toBe(250);
    for (const k of [1, 2]) {
      expect(await load(file), `повтор ${k}`).toMatchObject({ total: 1, matched: 0, duplicates: 1, waiting: 0, unmatched: 0, mailed: 0 });
    }
    expect(await paidQty(pid)).toBe(250);                                    // не удвоилось
    expect(await paidRows(pid)).toBe(1);                                     // одна строка книги «оплачено»
    expect(await advance(pid)).toBe(0);
    const [i] = await invoices(pid);
    expect(i).toMatchObject({ status: "paid", sum: 3000000, paid: 3000000, credited_qty: 250 });
    const ps = await payments();
    expect(ps.map((x) => [x.doc_no, x.status, x.how])).toEqual([[`${DOC}1`, "matched", "number"]]);
    expect(await statementRows(pid)).toBe(1);                                // запись «кто загрузил» — одна, повтор её не пишет
    expect(mails).toEqual([]);
  });

  it("оплата больше счёта: аванс записан один раз, повторная выписка его не увеличивает", async () => {
    const { pid, no, inn } = await withInvoice(100);                        // 100 шт. × 130 ₽ = 13 000 ₽
    const file: Doc[] = [{ no: "2", date: "16.02.2027", sum: "14000.00", inn, purpose: `счёт ${no}` }];
    expect(await load(file)).toMatchObject({ matched: 1, duplicates: 0 });
    expect(await paidQty(pid)).toBe(100);
    expect(await advance(pid)).toBe(100000);                                 // 1 000 ₽ сверх счёта
    expect(await load(file)).toMatchObject({ matched: 0, duplicates: 1 });
    expect(await load(file)).toMatchObject({ matched: 0, duplicates: 1 });
    expect(await paidQty(pid)).toBe(100);
    expect(await advance(pid)).toBe(100000);
    expect(await advanceRows(pid)).toBe(1);
    expect((await invoices(pid))[0]).toMatchObject({ status: "paid", paid: 1400000, credited_qty: 100 });
  });

  it("платёж меньше счёта: повтор не прибавляет сумму на счёте и не шлёт второе письмо; доплата закрывает счёт один раз, повтор обоих файлов ничего не меняет", async () => {
    const { pid, no, inn } = await withInvoice(100);                        // 13 000 ₽
    const first: Doc[] = [{ no: "3a", date: "16.02.2027", sum: "5000.00", inn, purpose: `счёт ${no}` }];
    const second: Doc[] = [{ no: "3b", date: "20.02.2027", sum: "8000.00", inn, purpose: `счёт ${no}` }];
    expect(await load(first)).toMatchObject({ waiting: 1, matched: 0, mailed: 1 });
    expect(mails).toHaveLength(1);                                           // письмо «ждём доплату»
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 500000 });
    expect(await load(first)).toMatchObject({ waiting: 0, matched: 0, duplicates: 1, mailed: 0 });
    expect(mails).toHaveLength(1);                                           // второго письма нет
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 500000 });   // 5 000 ₽ не превратились в 10 000
    expect(await paidQty(pid)).toBe(0);
    expect(await load(second)).toMatchObject({ matched: 1, duplicates: 0 });
    expect(await paidQty(pid)).toBe(100);
    expect((await invoices(pid))[0]).toMatchObject({ status: "paid", paid: 1300000, credited_qty: 100 });
    expect(await load([...first, ...second])).toMatchObject({ total: 2, duplicates: 2, matched: 0, waiting: 0, mailed: 0 });
    expect(await paidQty(pid)).toBe(100);
    expect(await paidRows(pid)).toBe(1);
    expect(await advance(pid)).toBe(0);
    expect((await payments()).map((x) => [x.doc_no, x.status])).toEqual([[`${DOC}3a`, "matched"], [`${DOC}3b`, "matched"]]);
  });

  it("платёж не опознан: в списке «разобрать» одна строка, письмо клиенту одно; повторная загрузка не плодит ни строк, ни писем", async () => {
    const { pid, inn } = await withInvoice(100);
    const file: Doc[] = [{ no: "4", date: "16.02.2027", sum: "777.00", inn, purpose: `код партнёра RL-${pid}, без номера счёта` }];
    expect(await load(file)).toMatchObject({ unmatched: 1, matched: 0, mailed: 1 });
    expect(mails).toHaveLength(1);
    expect(await load(file)).toMatchObject({ unmatched: 0, matched: 0, duplicates: 1, mailed: 0 });
    expect(mails).toHaveLength(1);
    expect((await payments()).map((x) => [x.doc_no, x.status, x.partner_id])).toEqual([[`${DOC}4`, "unmatched", pid]]);
    expect(await paidQty(pid)).toBe(0);
    expect(await advance(pid)).toBe(0);
  });

  it("две одинаковые платёжки в одном файле: вторая — дубль, Пакет зачислен один раз", async () => {
    const { pid, no, inn } = await withInvoice(250);
    const d: Doc = { no: "5", date: "16.02.2027", sum: "30000.00", inn, purpose: `по счёту № ${no}` };
    expect(await load([d, d])).toMatchObject({ total: 2, matched: 1, duplicates: 1, unmatched: 0 });
    expect(await paidQty(pid)).toBe(250);
    expect(await paidRows(pid)).toBe(1);
    expect(await advance(pid)).toBe(0);
    expect(await payments()).toHaveLength(1);
  });

  it("одновременная загрузка одного файла двумя администраторами: зачислено один раз, один файл «зачёл», второй — «дубль»", async () => {
    const { pid, no, inn } = await withInvoice(250);
    const file: Doc[] = [{ no: "6", date: "16.02.2027", sum: "30000.00", inn, purpose: `счёт ${no}` }];
    const [a, b] = await Promise.all([load(file), load(file)]);
    expect([a.matched + b.matched, a.duplicates + b.duplicates]).toEqual([1, 1]);
    expect(await paidQty(pid)).toBe(250);
    expect(await paidRows(pid)).toBe(1);
    expect(await advance(pid)).toBe(0);
    expect(await payments()).toHaveLength(1);
    expect(await statementRows(pid)).toBe(1);
  });

  it("ключ платежа — номер, дата и ИНН: тот же номер с другим ИНН плательщика или в другой день — отдельный платёж, но оплаченный счёт второй раз не зачисляется", async () => {
    const { pid, no, inn } = await withInvoice(250);
    const d: Doc = { no: "7", date: "16.02.2027", sum: "30000.00", inn, purpose: `счёт ${no}` };
    expect(await load([d])).toMatchObject({ matched: 1 });
    expect(await load([{ ...d, inn: "7700000001" }])).toMatchObject({ duplicates: 0, unmatched: 1, matched: 0 });   // не дубль: другой плательщик
    expect(await load([{ ...d, date: "17.02.2027" }])).toMatchObject({ duplicates: 0, unmatched: 1, matched: 0 });  // не дубль: другой день
    expect(await paidQty(pid)).toBe(250);
    expect(await paidRows(pid)).toBe(1);
    expect(await payments()).toHaveLength(3);
  });

  it("платёж, разобранный вручную, при повторной выписке не возвращается в «разобрать» и второй раз не зачисляется", async () => {
    const { pid, no } = await withInvoice(100);
    const d: Doc = { no: "8", date: "16.02.2027", sum: "13000.00", inn: "7700000002", purpose: "оплата услуг без номера" };
    expect(await load([d])).toMatchObject({ unmatched: 1, matched: 0, mailed: 0 });
    const [row] = await pg`select id from partner_bank_payments where doc_no = ${DOC + "8"}`;
    expect(await Y.assignPayment(Number(row!.id), no, ACTOR)).toEqual({ ok: true, outcome: "matched" });
    expect(await paidQty(pid)).toBe(100);
    expect(await load([d])).toMatchObject({ duplicates: 1, unmatched: 0, matched: 0 });
    expect(await paidQty(pid)).toBe(100);
    expect(await paidRows(pid)).toBe(1);
    expect((await payments()).map((x) => [x.doc_no, x.status, x.how])).toEqual([[`${DOC}8`, "matched", "manual"]]);
    expect(await Y.listPayments(["unmatched"])).toEqual([]);
  });

  it("зачисление по счёту само не пускает второй раз: повторный вызов на оплаченном счёте отказывает и книгу не трогает", async () => {
    const { pid } = await withInvoice(250);
    const [i] = await invoices(pid);
    const { db } = await import("@/lib/db");
    expect(await db().transaction((tx) => Y.creditInvoiceTx(tx, Number(i!.id)))).toBe(true);
    expect(await paidQty(pid)).toBe(250);
    expect(await db().transaction((tx) => Y.creditInvoiceTx(tx, Number(i!.id)))).toBe(false);
    expect(await db().transaction((tx) => Y.creditInvoiceTx(tx, Number(i!.id), 10, 199))).toBe(false);     // и с другим числом — тоже
    expect(await paidQty(pid)).toBe(250);
    expect(await paidRows(pid)).toBe(1);
    expect((await invoices(pid))[0]).toMatchObject({ status: "paid", credited_qty: 250 });
  });

  it("файл с новым и уже бывшим платежом: бывший — дубль, новый — зачислен; другой счёт другого месяца не задет", async () => {
    const { pid, no, inn } = await withInvoice(100);                        // февраль, 13 000 ₽
    await R.runSubscriptions({ now: at("2027-03-15"), send });
    const [feb, mar] = await invoices(pid);
    expect(feb!.invoice_no).toBe(no);
    const a: Doc = { no: "9a", date: "16.02.2027", sum: "13000.00", inn, purpose: `счёт ${feb!.invoice_no}` };
    const b: Doc = { no: "9b", date: "16.03.2027", sum: "13000.00", inn, purpose: `счёт ${mar!.invoice_no}` };
    expect(await load([a])).toMatchObject({ matched: 1 });
    expect(await load([a, b])).toMatchObject({ total: 2, duplicates: 1, matched: 1 });
    expect(await paidQty(pid)).toBe(200);
    expect(await paidRows(pid)).toBe(2);
    expect((await invoices(pid)).map((x) => [x.status, x.credited_qty])).toEqual([["paid", 100], ["paid", 100]]);
    expect(await load([a, b])).toMatchObject({ total: 2, duplicates: 2, matched: 0 });
    expect(await paidQty(pid)).toBe(200);
  });
});
