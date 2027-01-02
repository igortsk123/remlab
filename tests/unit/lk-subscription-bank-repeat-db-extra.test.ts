import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Z4472 (доделка к Z4012, план Астры №960, ДЕНЬГИ): два РАЗНЫХ частичных платежа подряд. Тест Z4012 (`lk-subscription-bank-repeat-db.test.ts`, его не трогаем) держит «недоплата 5 000 ₽ и доплата 8 000 ₽», где
// второй платёж закрывает счёт; не проверялось, что ДВА платежа, каждый из которых счёт не закрывает, КОПЯТСЯ на счёте (а не затирают друг друга), остаток и журнал верные, а повтор любого из них ничего не удваивает.
// Правило TG 2000: единица платной услуги — законченная планировка; частичные платежи и повторы число единиц (Пакет в книге) не меняют — Пакет зачисляется один раз, когда счёт оплачен полностью.
// На НАСТОЯЩЕЙ Postgres, только при TEST_DATABASE_URL (пустая локальная база; охранник ниже). Ожидаемые числа — литералы из цен сетки (100 шт. по 130 ₽ = 13 000 ₽ = 1 300 000 коп), не вычисленные кодом проверяемой функции.

const URL = process.env.TEST_DATABASE_URL;
const P = "bk4472-";
const DOC = "Z4472-";
const ACTOR = "z4472-частичные";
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
const ledgerRows = async (id: string): Promise<number> => Number((await pg`select count(*) as n from partner_limit_ledger where partner_id = ${id}`)[0]!.n);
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

/** Партнёр с подпиской на qty шт. и открытым счётом за февраль; письма самой подписки (подтверждение, счёт) не считаем. */
async function withInvoice(qty: number): Promise<{ pid: string; no: string; inn: string }> {
  const pid = await partner();
  await sub(pid, qty);
  await R.runSubscriptions({ now: at("2027-02-15"), send });
  const [i] = await invoices(pid);
  mails = [];
  return { pid, no: String(i!.invoice_no), inn: innOf.get(pid)! };
}

describe.skipIf(!URL)("подписка: два разных частичных платежа подряд (Z4472, real postgres)", () => {
  beforeAll(async () => {
    // охранник: только пустая локальная база — тест пишет и стирает строки в денежных таблицах
    const host = new globalThis.URL(URL!).hostname;
    if (!["127.0.0.1", "localhost", "::1", "[::1]"].includes(host) || process.env.NODE_ENV === "production") throw new Error("Z4472: TEST_DATABASE_URL только локальная");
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

  it("три разных платежа по очереди (4 000 + 3 000 + 6 000 = 13 000 ₽): сумма копится на счёте, Пакет — только после третьего, один раз; повтор любого файла ничего не меняет", async () => {
    const { pid, no, inn } = await withInvoice(100);                        // 13 000 ₽ = 1 300 000 коп
    const a: Doc = { no: "1a", date: "16.02.2027", sum: "4000.00", inn, purpose: `счёт ${no}` };
    const b: Doc = { no: "1b", date: "17.02.2027", sum: "3000.00", inn, purpose: `счёт ${no}` };
    const c: Doc = { no: "1c", date: "18.02.2027", sum: "6000.00", inn, purpose: `счёт ${no}` };

    expect(await load([a])).toMatchObject({ total: 1, waiting: 1, matched: 0, duplicates: 0, mailed: 1 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 400000, credited_qty: null });
    expect(await load([b])).toMatchObject({ total: 1, waiting: 1, matched: 0, duplicates: 0, mailed: 1 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 700000 });    // 4 000 + 3 000: платежи копятся, а не затирают друг друга
    expect(mails).toHaveLength(2);                                                       // по письму «ждём доплату» на каждый частичный платёж
    expect(await paidQty(pid)).toBe(0);                                                  // частичные платежи единиц не дают
    expect(await ledgerRows(pid)).toBe(0);
    expect((await payments()).map((x) => [x.doc_no, x.status])).toEqual([[`${DOC}1a`, "waiting"], [`${DOC}1b`, "waiting"]]);
    expect(await statementRows(pid)).toBe(2);

    expect(await load([c])).toMatchObject({ total: 1, matched: 1, waiting: 0, duplicates: 0, mailed: 0 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "paid", paid: 1300000, credited_qty: 100 });
    expect(await paidQty(pid)).toBe(100);                                                // Пакет — один раз, на полную сумму
    expect(await ledgerRows(pid)).toBe(1);
    expect(await advance(pid)).toBe(0);
    expect((await payments()).map((x) => [x.doc_no, x.status])).toEqual([[`${DOC}1a`, "matched"], [`${DOC}1b`, "matched"], [`${DOC}1c`, "matched"]]);   // ждавшие закрыты вместе с последним
    expect(await statementRows(pid)).toBe(3);
    expect(mails).toHaveLength(2);                                                       // закрывающий платёж письма «ждём» не шлёт

    for (const f of [[a], [b], [c], [a, b, c]]) {
      expect(await load(f), `повтор ${f.map((x) => x.no).join("+")}`).toMatchObject({ duplicates: f.length, matched: 0, waiting: 0, unmatched: 0, mailed: 0 });
    }
    expect((await invoices(pid))[0]).toMatchObject({ status: "paid", paid: 1300000, credited_qty: 100 });
    expect(await paidQty(pid)).toBe(100);
    expect(await ledgerRows(pid)).toBe(1);
    expect(await advance(pid)).toBe(0);
    expect(await statementRows(pid)).toBe(3);
    expect(await payments()).toHaveLength(3);
    expect(mails).toHaveLength(2);
  });

  it("повтор первого платежа между двумя разными не удваивает его: 5 000 → повтор → 3 000 → повтор обоих — на счёте ровно 8 000 ₽, счёт открыт, единиц нет", async () => {
    const { pid, no, inn } = await withInvoice(100);
    const a: Doc = { no: "2a", date: "16.02.2027", sum: "5000.00", inn, purpose: `счёт ${no}` };
    const b: Doc = { no: "2b", date: "19.02.2027", sum: "3000.00", inn, purpose: `счёт ${no}` };
    expect(await load([a])).toMatchObject({ waiting: 1, duplicates: 0 });
    expect(await load([a])).toMatchObject({ waiting: 0, duplicates: 1, mailed: 0 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 500000 });
    expect(await load([b])).toMatchObject({ waiting: 1, duplicates: 0 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 800000 });
    expect(await load([a, b])).toMatchObject({ total: 2, duplicates: 2, waiting: 0, matched: 0, mailed: 0 });
    expect(await load([b, a])).toMatchObject({ total: 2, duplicates: 2, waiting: 0, matched: 0, mailed: 0 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 800000 });   // не 10 000 и не 16 000
    expect(await paidQty(pid)).toBe(0);
    expect(await ledgerRows(pid)).toBe(0);
    expect(await advance(pid)).toBe(0);
    expect(mails).toHaveLength(2);
    expect((await payments()).map((x) => [x.doc_no, x.status, x.how])).toEqual([[`${DOC}2a`, "waiting", "number"], [`${DOC}2b`, "waiting", "number"]]);
  });

  it("два разных платежа в одном файле: оба учтены, сумма — их сумма; повтор файла — два дубля", async () => {
    const { pid, no, inn } = await withInvoice(100);
    const file: Doc[] = [
      { no: "3a", date: "16.02.2027", sum: "2500.00", inn, purpose: `счёт ${no}` },
      { no: "3b", date: "16.02.2027", sum: "4500.00", inn, purpose: `счёт ${no}` },
    ];
    expect(await load(file)).toMatchObject({ total: 2, waiting: 2, matched: 0, duplicates: 0, mailed: 2 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 700000 });   // 2 500 + 4 500
    expect(await load(file)).toMatchObject({ total: 2, duplicates: 2, waiting: 0, matched: 0, mailed: 0 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 700000 });
    expect(await paidQty(pid)).toBe(0);
    expect(await statementRows(pid)).toBe(2);
    expect(await payments()).toHaveLength(2);
  });

  it("два частичных платежа вместе дают больше счёта (5 000 + 9 000 = 14 000): Пакет один раз, аванс 1 000 ₽ одной строкой; повторы их не увеличивают", async () => {
    const { pid, no, inn } = await withInvoice(100);
    const a: Doc = { no: "4a", date: "16.02.2027", sum: "5000.00", inn, purpose: `счёт ${no}` };
    const b: Doc = { no: "4b", date: "17.02.2027", sum: "9000.00", inn, purpose: `счёт ${no}` };
    expect(await load([a])).toMatchObject({ waiting: 1 });
    expect(await load([b])).toMatchObject({ matched: 1, waiting: 0 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "paid", paid: 1400000, credited_qty: 100 });
    expect(await paidQty(pid)).toBe(100);
    expect(await advance(pid)).toBe(100000);                                             // 14 000 − 13 000
    expect(await advanceRows(pid)).toBe(1);
    expect(await load([a, b])).toMatchObject({ duplicates: 2, matched: 0, waiting: 0, mailed: 0 });
    expect(await load([b])).toMatchObject({ duplicates: 1, matched: 0 });
    expect(await paidQty(pid)).toBe(100);
    expect(await advance(pid)).toBe(100000);
    expect(await advanceRows(pid)).toBe(1);
    expect(await ledgerRows(pid)).toBe(1);
    expect((await payments()).map((x) => x.status)).toEqual(["matched", "matched"]);
  });

  it("тот же номер платёжки, но другой день и другая сумма — это ДРУГОЙ платёж (ключ — номер, дата и ИНН): оба учтены; тот же номер и день — повтор", async () => {
    const { pid, no, inn } = await withInvoice(100);
    const a: Doc = { no: "5", date: "16.02.2027", sum: "2000.00", inn, purpose: `счёт ${no}` };
    const b: Doc = { no: "5", date: "17.02.2027", sum: "3000.00", inn, purpose: `счёт ${no}` };
    expect(await load([a])).toMatchObject({ waiting: 1, duplicates: 0 });
    expect(await load([b])).toMatchObject({ waiting: 1, duplicates: 0 });              // не дубль: другой день
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 500000 });
    expect(await load([a, b])).toMatchObject({ duplicates: 2, waiting: 0 });
    expect((await invoices(pid))[0]).toMatchObject({ status: "open", paid: 500000 });
    expect(await payments()).toHaveLength(2);
    expect(await paidQty(pid)).toBe(0);
  });

  it("два частичных платежа на РАЗНЫЕ счета (февраль и март) не смешиваются: у каждого счёта своя сумма; закрытие одного второй не закрывает", async () => {
    const { pid, no, inn } = await withInvoice(100);
    await R.runSubscriptions({ now: at("2027-03-15"), send });
    const [feb, mar] = await invoices(pid);
    expect(feb!.invoice_no).toBe(no);
    mails = [];
    const a: Doc = { no: "6a", date: "16.02.2027", sum: "6000.00", inn, purpose: `счёт ${feb!.invoice_no}` };
    const b: Doc = { no: "6b", date: "16.03.2027", sum: "2000.00", inn, purpose: `счёт ${mar!.invoice_no}` };
    expect(await load([a, b])).toMatchObject({ total: 2, waiting: 2, matched: 0 });
    expect((await invoices(pid)).map((x) => [x.status, x.paid])).toEqual([["open", 600000], ["open", 200000]]);
    const close: Doc = { no: "6c", date: "20.02.2027", sum: "7000.00", inn, purpose: `счёт ${feb!.invoice_no}` };
    expect(await load([close])).toMatchObject({ matched: 1 });
    expect((await invoices(pid)).map((x) => [x.status, x.paid, x.credited_qty])).toEqual([["paid", 1300000, 100], ["open", 200000, null]]);
    expect(await paidQty(pid)).toBe(100);                                                // только за февраль
    expect(await load([a, b, close])).toMatchObject({ duplicates: 3, matched: 0, waiting: 0 });
    expect((await invoices(pid)).map((x) => [x.status, x.paid])).toEqual([["paid", 1300000], ["open", 200000]]);
    expect(await paidQty(pid)).toBe(100);
    expect((await payments()).map((x) => [x.doc_no, x.status])).toEqual([[`${DOC}6a`, "matched"], [`${DOC}6b`, "waiting"], [`${DOC}6c`, "matched"]]);   // мартовский всё ещё ждёт
  });
});
