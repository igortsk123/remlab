import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";

// Подписка (Z134, Приложение № 2): заявка → подтверждение → правки по правилу 5 рабочих дней; суточный таймер и ежемесячный счёт;
// выписка банка → зачисление по номеру / коду / ИНН; аванс; «наибольшее целое». На НАСТОЯЩЕЙ Postgres, только при TEST_DATABASE_URL.

const URL = process.env.TEST_DATABASE_URL;
const P = "sub-";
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

async function partner(o: { inn?: string | null; legal?: boolean; contract?: boolean } = {}): Promise<string> {
  const id = `${P}${Date.now().toString(36)}${++n}`;
  // договор в карточке есть по умолчанию: подписку без него не оформляем (Z179)
  await pg`insert into partners (id, name, mode, email, legal_name, inn, contract_no, contract_date) values (${id}, ${"Этажи " + id}, 'live', ${id + "@x.test"}, ${o.legal === false ? null : "ООО «Этажи»"}, ${o.legal === false ? null : (o.inn ?? "7202106387")}, ${o.contract === false ? null : "ЭТ-1/26"}, ${o.contract === false ? null : "2026-12-20"})`;
  return id;
}
const paidQty = async (id: string): Promise<number> => Number((await pg`select coalesce(sum(qty), 0) as n from partner_limit_ledger where partner_id = ${id} and kind = 'paid'`)[0]!.n);
const advance = async (id: string): Promise<number> => Number((await pg`select coalesce(sum(amount_kop), 0) as n from partner_advance where partner_id = ${id}`)[0]!.n);
const invoices = (id: string) => pg`select id, to_char(month, 'YYYY-MM-DD') as month, to_char(invoice_date, 'YYYY-MM-DD') as invoice_date, qty, unit_rub, gross_kop::int as gross, advance_kop::int as adv, sum_kop::int as sum, invoice_no, status, purpose, credited_qty from partner_sub_invoices where partner_id = ${id} order by id`;

/** Подписка, поданная и подтверждённая. */
async function sub(pid: string, o: { qty?: number; day?: number; month?: string; now?: Date } = {}): Promise<number> {
  const r = await R.requestSubscription({ partnerId: pid, qty: o.qty ?? 250, day: o.day ?? 15, firstMonth: o.month ?? "2027-02", invoiceEmail: `${pid}@buh.test`, source: "admin", now: o.now ?? at("2027-01-20") });
  if (!r.ok) throw new Error(`request ${r.error}`);
  const c = await R.confirmSubscription(r.id, { now: o.now ?? at("2027-01-20"), send });
  if (!c.ok) throw new Error(`confirm ${c.error}`);
  return r.id;
}

/** Выписка 1С (Windows-1251, как из клиент-банка): входящие платёжки нам. */
type Doc = { no: string; date: string; sum: string; inn?: string; purpose: string; to?: string };
function statement(docs: Doc[]): Buffer {
  const text = ["1CClientBankExchange", "ВерсияФормата=1.03", "Кодировка=Windows", "Отправитель=Банк", "СекцияРасчСчет", "РасчСчет=40802810000000000000", "КонецРасчСчет"]
    .concat(docs.flatMap((d) => ["СекцияДокумент=Платежное поручение", `Номер=${d.no}`, `Дата=${d.date}`, `Сумма=${d.sum}`, `ПлательщикИНН=${d.inn ?? "7202106387"}`, "Плательщик1=ООО Этажи", `ПолучательИНН=${d.to ?? OUR_INN}`, `НазначениеПлатежа=${d.purpose}`, "КонецДокумента"]))
    .concat(["КонецФайла"]).join("\r\n");
  // файл в Windows-1251, как из клиент-банка: кодируем вручную
  const map = new Map<string, number>();
  const dec = new TextDecoder("windows-1251");
  for (let b = 0x80; b <= 0xff; b++) map.set(dec.decode(Uint8Array.of(b)), b);
  const out: number[] = [];
  for (const ch of text) {
    if (ch.charCodeAt(0) < 0x80) out.push(ch.charCodeAt(0));
    else out.push(map.get(ch) ?? 0x3f);
  }
  return Buffer.from(out);
}
const importDocs = (docs: Doc[]) => Y.importStatement(statement(docs), { ourInn: OUR_INN, actor: "тест", send });

describe.skipIf(!URL)("подписка: заявка, ежемесячный счёт, оплата по выписке, аванс (real postgres)", () => {
  beforeAll(async () => {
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
    await pg`delete from partner_bank_payments where partner_id in (${own}) or doc_no like 'T%'`;
    await pg`delete from partner_sub_invoices where partner_id in (${own})`;
    await pg`delete from partner_subscription_changes where subscription_id in (select id from partner_subscriptions where partner_id in (${own}))`;
    await pg`delete from partner_subscriptions where partner_id in (${own})`;
    await pg`delete from partner_topup_requests where partner_id in (${own})`;
    await pg`delete from partner_limit_ledger where partner_id in (${own})`;
    await pg`delete from partners where id like ${P + "%"}`;
    mails = [];
  };
  beforeEach(clean);
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  // ---------- 1. подписка в базе ----------
  it("заявка → подтверждение (письмо со всеми полями) → правка за 5 рабочих дней действует с ближайшего счёта → правка позже — со следующего", async () => {
    const pid = await partner();
    const req = await R.requestSubscription({ partnerId: pid, qty: 250, day: 15, firstMonth: "2027-02", invoiceEmail: "buh@etazhi.test", source: "email", now: at("2027-01-20") });
    expect(req.ok).toBe(true);
    const id = (req as { id: number }).id;
    const [row0] = await pg`select status, confirmed_at from partner_subscriptions where id = ${id}`;
    expect(row0).toMatchObject({ status: "active", confirmed_at: null });            // заявка ещё не подтверждена
    // второй действующей подписки у партнёра быть не может
    expect(await R.requestSubscription({ partnerId: pid, qty: 10, day: 1, firstMonth: "2027-02", invoiceEmail: "buh@etazhi.test", source: "cabinet", now: at("2027-01-20") })).toEqual({ ok: false, error: "exists" });

    const c = await R.confirmSubscription(id, { now: at("2027-01-20"), send });
    expect(c).toEqual({ ok: true, mailed: true, firstInvoice: "2027-02-15" });
    expect(await R.confirmSubscription(id, { send })).toEqual({ ok: false, error: "already" });   // повторное подтверждение письмо второй раз не шлёт
    expect(mails).toHaveLength(1);

    // правка А за 5 рабочих дней до счёта 15.02 (последний день подачи — пн 08.02): 05.02 — успела, действует с февральского счёта
    const a = await R.changeSubscription({ subscriptionId: id, partnerId: pid, qty: 100, source: "cabinet", now: at("2027-02-05"), send });
    expect(a).toMatchObject({ ok: true, fromMonth: "2027-02-01", effectiveDate: "2027-02-15" });
    // правка Б позже срока (10.02): февральский счёт уже не меняется, действует с мартовского
    const b = await R.changeSubscription({ subscriptionId: id, partnerId: pid, day: 20, source: "email", now: at("2027-02-10"), send });
    expect(b).toMatchObject({ ok: true, fromMonth: "2027-03-01", effectiveDate: "2027-03-22" });   // 20.03.2027 — суббота → понедельник 22.03

    const v = await R.subscriptionView(pid, at("2027-02-10"));
    expect(v.subscription).toMatchObject({ number: "П-" + String(id).padStart(4, "0"), qty: 100, unit: 130, sum: 13000, nextInvoice: "2027-02-15" });
    expect(v.subscription!.scheduled).toEqual([{ fromMonth: "2027-03-01", qty: null, day: 20, cancel: false }]);

    // таймер: февральский счёт — на 100 шт. (правка А), мартовский — на 100 шт. и со сдвинутым числом (правка Б)
    await R.runSubscriptions({ now: at("2027-02-15"), send });
    await R.runSubscriptions({ now: at("2027-03-22"), send });
    const inv = await invoices(pid);
    expect(inv.map((x) => [x.month, x.invoice_date, x.qty, x.sum])).toEqual([["2027-02-01", "2027-02-15", 100, 1300000], ["2027-03-01", "2027-03-22", 100, 1300000]]);
    // изменения записаны в журнал с источником
    expect((await pg`select source from partner_subscription_changes where subscription_id = ${id} order by id`).map((x) => x.source)).toEqual(["cabinet", "email"]);
  });

  it("правка ровно за 5 рабочих дней успевает, на день позже — со следующего месяца; отмена тем же правилом; плохие значения отклоняются", async () => {
    const pid = await partner();
    const id = await sub(pid);                                          // счёт 15.02.2027
    expect(await R.changeSubscription({ subscriptionId: id, partnerId: pid, qty: 0, source: "cabinet" })).toEqual({ ok: false, error: "bad_qty" });
    expect(await R.changeSubscription({ subscriptionId: id, partnerId: pid, day: 29, source: "cabinet" })).toEqual({ ok: false, error: "bad_day" });
    expect(await R.changeSubscription({ subscriptionId: id, partnerId: pid, invoiceEmail: "не-почта", source: "cabinet" })).toEqual({ ok: false, error: "bad_email" });
    expect(await R.changeSubscription({ subscriptionId: id, partnerId: pid, source: "cabinet" })).toEqual({ ok: false, error: "nothing" });
    expect(await R.changeSubscription({ subscriptionId: id, partnerId: "sub-чужой", qty: 10, source: "cabinet" })).toEqual({ ok: false, error: "not_found" });
    const last = await R.changeSubscription({ subscriptionId: id, partnerId: pid, qty: 50, source: "cabinet", now: at("2027-02-08", 23) });
    expect(last).toMatchObject({ ok: true, fromMonth: "2027-02-01" });
    const late = await R.changeSubscription({ subscriptionId: id, partnerId: pid, qty: 10, source: "cabinet", now: at("2027-02-09", 1) });
    expect(late).toMatchObject({ ok: true, fromMonth: "2027-03-01" });
    // отмена: действует с ближайшего неподготовленного месяца по тому же правилу (09.02 — поздно для февраля) → с марта; в феврале счёт ещё придёт
    const cancel = await R.changeSubscription({ subscriptionId: id, partnerId: pid, cancel: true, source: "cabinet", now: at("2027-02-09", 2), send });
    expect(cancel).toMatchObject({ ok: true, fromMonth: "2027-03-01" });
    await R.runSubscriptions({ now: at("2027-02-15"), send });
    await R.runSubscriptions({ now: at("2027-03-15"), send });
    const inv = await invoices(pid);
    expect(inv.map((x) => [x.month, x.qty])).toEqual([["2027-02-01", 50]]);        // мартовского счёта нет
    expect((await pg`select status, to_char(cancelled_from, 'YYYY-MM-DD') as c from partner_subscriptions where id = ${id}`)[0]).toMatchObject({ status: "cancelled", c: "2027-03-01" });
    // отменённую подписку менять нельзя, новую подать можно
    expect(await R.changeSubscription({ subscriptionId: id, partnerId: pid, qty: 5, source: "cabinet" })).toEqual({ ok: false, error: "not_active" });
    expect((await R.requestSubscription({ partnerId: pid, qty: 5, day: 3, firstMonth: "2027-04", invoiceEmail: "b@x.test", source: "cabinet", now: at("2027-03-20") })).ok).toBe(true);
  });

  it("заявка: первый счёт в прошлом, чужой формат, нет данных покупателя — отказ", async () => {
    const pid = await partner();
    expect(await R.requestSubscription({ partnerId: pid, qty: 10, day: 1, firstMonth: "2027-01", invoiceEmail: "b@x.test", source: "admin", now: at("2027-01-20") })).toEqual({ ok: false, error: "first_in_past" });
    expect(await R.requestSubscription({ partnerId: pid, qty: 10, day: 1, firstMonth: "2027-13", invoiceEmail: "b@x.test", source: "admin" })).toEqual({ ok: false, error: "bad_month" });
    expect(await R.requestSubscription({ partnerId: pid, qty: 10.5, day: 1, firstMonth: "2027-02", invoiceEmail: "b@x.test", source: "admin" })).toEqual({ ok: false, error: "bad_qty" });
    const bare = await partner({ legal: false });
    expect(await R.requestSubscription({ partnerId: bare, qty: 10, day: 1, firstMonth: "2027-02", invoiceEmail: "b@x.test", source: "admin", now: at("2027-01-20") })).toEqual({ ok: false, error: "buyer_required" });
    const ok = await R.requestSubscription({ partnerId: bare, qty: 10, day: 1, firstMonth: "2027-02", invoiceEmail: "b@x.test", source: "admin", now: at("2027-01-20"), buyer: { name: "ООО «Этажи»", inn: "7202106387", kpp: "720301001" }, contractNo: "ЭТ-12/26", contractDate: "2026-12-20" });
    expect(ok.ok).toBe(true);
    expect((await pg`select legal_name, inn, kpp, contract_no, to_char(contract_date, 'YYYY-MM-DD') as cd from partners where id = ${bare}`)[0]).toMatchObject({ legal_name: "ООО «Этажи»", inn: "7202106387", kpp: "720301001", contract_no: "ЭТ-12/26", cd: "2026-12-20" });
  });

  // ---------- 1а. без договора подписки нет (Z179, ❓467) ----------
  it("подписка без договора: отказ no_contract с любого пути, строки подписки нет, карточка не тронута; с договором — оформляется", async () => {
    const pid = await partner({ contract: false });
    const base = { partnerId: pid, qty: 100, day: 10, firstMonth: "2027-02", invoiceEmail: "b@x.test", now: at("2027-01-20") };
    for (const source of ["admin", "email", "cabinet"] as const) {
      expect(await R.requestSubscription({ ...base, source })).toEqual({ ok: false, error: "no_contract" });
    }
    for (const no of ["", "   "]) {
      await pg`update partners set contract_no = ${no}, contract_date = null where id = ${pid}`;
      expect(await R.requestSubscription({ ...base, source: "admin" })).toEqual({ ok: false, error: "no_contract" });
    }
    expect(Number((await pg`select count(*)::int as n from partner_subscriptions where partner_id = ${pid}`)[0]!.n)).toBe(0);
    await pg`update partners set contract_no = '7/2026', contract_date = '2026-12-21' where id = ${pid}`;
    expect((await R.requestSubscription({ ...base, source: "cabinet" })).ok).toBe(true);
  });

  it("номер договора из заявки кабинета игнорируется (пишет админ или разбор договора); из письма админа — принимается и подписка оформляется", async () => {
    const pid = await partner({ contract: false });
    const base = { partnerId: pid, qty: 100, day: 10, firstMonth: "2027-02", invoiceEmail: "b@x.test", now: at("2027-01-20") };
    expect(await R.requestSubscription({ ...base, source: "cabinet", contractNo: "САМ-1", contractDate: "2026-12-20" })).toEqual({ ok: false, error: "no_contract" });
    expect((await pg`select contract_no, contract_date from partners where id = ${pid}`)[0]).toMatchObject({ contract_no: null, contract_date: null });
    expect((await R.requestSubscription({ ...base, source: "admin", contractNo: "ЭТ-9/26", contractDate: "2026-12-20" })).ok).toBe(true);
    expect((await pg`select contract_no from partners where id = ${pid}`)[0]!.contract_no).toBe("ЭТ-9/26");
  });

  it("месячный счёт без договора не выписывается (строки счёта нет, номер из очереди не берётся), админу ❗ раз в сутки; внесли номер — выписывается ближайшим запуском, с «Основание»", async () => {
    const pid = await partner();
    await sub(pid, { day: 15 });
    await pg`update partners set contract_no = null, contract_date = null where id = ${pid}`;
    const last = async () => Number((await pg`select last_value::int as n from partner_invoice_seq`)[0]!.n);
    const seq0 = await last();
    const told: string[] = [];
    const run = (alert: boolean) => R.runSubscriptions({ now: at("2027-02-15"), send, alert, notify: (t) => { told.push(t); } });
    expect(await run(true)).toMatchObject({ issued: 0, noContract: 1 });
    expect((await invoices(pid)).length).toBe(0);
    expect(await last()).toBe(seq0);
    expect(told.length).toBe(1);
    expect(told[0]).toContain("❗");
    expect(told[0]).toContain("Этажи " + pid);
    await run(false);   // вне окна «раз в сутки» — молчит
    expect(told.length).toBe(1);
    await pg`update partners set contract_no = 'ЭТ-1/26', contract_date = '2026-12-20' where id = ${pid}`;
    expect(await run(true)).toMatchObject({ issued: 1, noContract: 0 });
    const inv = await invoices(pid);
    expect(inv.length).toBe(1);
    expect(inv[0]!.purpose).toContain("ЭТ-1/26");
    expect(told.length).toBe(1);
  });

  // ---------- 2. письмо подтверждения ----------
  it("письмо подтверждения: номер, объём, цена ступени из pakety.json, сумма, число, первый счёт, код партнёра", async () => {
    const pid = await partner();
    const id = await sub(pid, { qty: 153, day: 28, month: "2027-03" });
    const m = mails.at(-1)!;
    expect(m.to).toBe(`${pid}@buh.test`);
    expect(m.text).toContain(`П-${String(id).padStart(4, "0")}`);
    expect(m.text).toContain("153 шт.");
    expect(m.text).toContain("130 ₽");                                  // ступень 100–249 по pakety.json
    expect(m.text).toContain("19 890 ₽");                               // 153 × 130
    expect(m.text).toContain("28-е");
    expect(m.text).toContain("29.03.2027");                             // 28.03.2027 — воскресенье → ближайший рабочий понедельник 29.03
    expect(m.text).toContain(`RL-${pid}`);
  });

  // ---------- 3–4. ежемесячный счёт и назначение платежа ----------
  it("таймер: число выпало на выходной — счёт в ближайший рабочий; повтор в тот же день второй счёт не создаёт; назначение платежа — по шаблону, не больше 210", async () => {
    const pid = await partner();
    await pg`update partners set contract_no = 'ЭТ-12/26', contract_date = '2026-12-20' where id = ${pid}`;
    await sub(pid, { day: 20, month: "2027-03", qty: 250 });            // 20.03.2027 — суббота → понедельник 22.03
    expect((await R.runSubscriptions({ now: at("2027-03-20"), send })).issued).toBe(0);
    expect((await R.runSubscriptions({ now: at("2027-03-21"), send })).issued).toBe(0);
    const first = await R.runSubscriptions({ now: at("2027-03-22"), send });
    expect(first).toMatchObject({ issued: 1, mailed: 1 });
    const again = await R.runSubscriptions({ now: at("2027-03-22", 20), send });
    expect(again).toMatchObject({ issued: 0, mailed: 0 });
    const [i] = await invoices(pid);
    expect(i).toMatchObject({ qty: 250, unit_rub: 120, gross: 3000000, adv: 0, sum: 3000000, status: "open", invoice_date: "2027-03-22" });
    expect(i!.purpose).toContain(`№ ${i!.invoice_no} от 22.03.2027`);
    expect(i!.purpose).toContain(`RL-${pid}`);
    expect(i!.purpose).toContain("Лицензионное вознаграждение, Пакет 250 шт. НДС не облагается");
    expect(String(i!.purpose).length).toBeLessThanOrEqual(210);
    const mail = mails.at(-1)!;
    expect(mail.to).toBe(`${pid}@buh.test`);
    expect(mail.text).toContain(i!.purpose as string);
    expect(mail.text).toContain("30 000 ₽");
    const pdf = await R.subInvoicePdf(pid, Number(i!.id));
    expect(pdf!.pdf.subarray(0, 5).toString()).toBe("%PDF-");
    expect(await R.subInvoicePdf("sub-чужой", Number(i!.id))).toBeNull();
    // следующий месяц — свой счёт; неподтверждённая подписка счёта не получает
    expect((await R.runSubscriptions({ now: at("2027-04-20"), send })).issued).toBe(1);
    const other = await partner();
    const rq = await R.requestSubscription({ partnerId: other, qty: 10, day: 1, firstMonth: "2027-04", invoiceEmail: "o@x.test", source: "cabinet", now: at("2027-03-25") });
    expect(rq.ok).toBe(true);
    await R.runSubscriptions({ now: at("2027-04-05"), send });
    expect((await invoices(other)).length).toBe(0);
  });

  it("счёт подписки не отменяет открытый разовый счёт; три неоплаченных подряд — четвёртый всё равно выставляется, статус не меняется, писем «пауза» нет; оплата старого счёта позже зачисляет его объём", async () => {
    const pid = await partner();
    const [one] = await pg`insert into partner_topup_requests (partner_id, qty, unit_rub, sum_rub, status, invoice_no) values (${pid}, 10, 199, 1990, 'open', 'ONE-1') returning id`;
    await sub(pid, { day: 15, month: "2027-02", qty: 100 });
    for (const d of ["2027-02-15", "2027-03-15", "2027-04-15", "2027-05-17"]) await R.runSubscriptions({ now: at(d), send });   // 15.05 — суббота → пн 17.05
    const inv = await invoices(pid);
    expect(inv.map((x) => x.month)).toEqual(["2027-02-01", "2027-03-01", "2027-04-01", "2027-05-01"]);
    expect(inv.every((x) => x.status === "open")).toBe(true);
    expect((await pg`select status from partner_topup_requests where id = ${one!.id}`)[0]!.status).toBe("open");     // разовый счёт на месте
    expect((await pg`select status from partner_subscriptions where partner_id = ${pid}`)[0]!.status).toBe("active");
    expect(mails.some((m) => /пауз|приостанов/i.test(m.subject + m.text))).toBe(false);
    expect(await paidQty(pid)).toBe(0);                                  // без оплаты планировки не зачисляются
    // оплата первого (старого) счёта по номеру — зачисляет его объём
    const r = await importDocs([{ no: "T1", date: "10.05.2027", sum: "13000.00", purpose: `Оплата по счёту № ${inv[0]!.invoice_no} от 15.02.2027` }]);
    expect(r).toMatchObject({ total: 1, matched: 1, unmatched: 0 });
    expect(await paidQty(pid)).toBe(100);
    const after = await invoices(pid);
    expect(after.map((x) => x.status)).toEqual(["paid", "open", "open", "open"]);
  });

  // ---------- 5. выписка банка ----------
  it("точная сумма по номеру счёта: Пакет зачислен по цене счёта, ledger paid с ценой; повтор той же выписки второй раз не зачисляет", async () => {
    const pid = await partner();
    await sub(pid, { qty: 250 });
    await R.runSubscriptions({ now: at("2027-02-15"), send });
    const [i] = await invoices(pid);
    const docs: Doc[] = [{ no: "T10", date: "16.02.2027", sum: "30000.00", purpose: `Оплата по счёту № ${i!.invoice_no} от 15.02.2027, код партнёра RL-${pid}. НДС не облагается` }];
    expect(await importDocs(docs)).toMatchObject({ total: 1, matched: 1, duplicates: 0 });
    expect(await paidQty(pid)).toBe(250);
    expect((await pg`select price_rub::int as p, note from partner_limit_ledger where partner_id = ${pid} and kind = 'paid'`)[0]).toMatchObject({ p: 120 });
    expect(await advance(pid)).toBe(0);
    expect(await importDocs(docs)).toMatchObject({ total: 1, matched: 0, duplicates: 1 });
    expect(await paidQty(pid)).toBe(250);                                // не удвоилось
    expect(await advance(pid)).toBe(0);
    // тот же номер п/п в другую дату — другой платёж (ключ — номер, дата и ИНН), но счёт уже оплачен — в «разобрать»
    expect(await importDocs([{ ...docs[0]!, date: "17.02.2027" }])).toMatchObject({ matched: 0, unmatched: 1 });
    expect(await paidQty(pid)).toBe(250);
  });

  it("больше счёта — Пакет и аванс отдельной денежной строкой; следующий счёт подписки уменьшается на аванс", async () => {
    const pid = await partner();
    await sub(pid, { qty: 100 });
    await R.runSubscriptions({ now: at("2027-02-15"), send });
    const [i] = await invoices(pid);
    expect(await importDocs([{ no: "T20", date: "16.02.2027", sum: "14000.00", purpose: `счёт ${i!.invoice_no}` }])).toMatchObject({ matched: 1 });
    expect(await paidQty(pid)).toBe(100);
    expect(await advance(pid)).toBe(100000);                             // 14 000 − 13 000 = 1 000 ₽ — деньги, не планировки
    await R.runSubscriptions({ now: at("2027-03-15"), send });
    const inv = await invoices(pid);
    expect(inv[1]).toMatchObject({ gross: 1300000, adv: 100000, sum: 1200000 });
    expect(await advance(pid)).toBe(0);                                  // аванс зачтён в счёт
    expect((await pg`select kind, amount_kop::int as a from partner_advance where partner_id = ${pid} order by id`).map((x) => [x.kind, x.a])).toEqual([["in", 100000], ["used", -100000]]);
    expect(String(inv[1]!.purpose)).toContain(`RL-${pid}`);
    // платёж ровно на уменьшенную сумму закрывает счёт
    expect(await importDocs([{ no: "T21", date: "16.03.2027", sum: "12000.00", purpose: `по счёту № ${inv[1]!.invoice_no}` }])).toMatchObject({ matched: 1 });
    expect(await paidQty(pid)).toBe(200);
  });

  it("аванс больше счёта закрывает счёт целиком и зачисляет Пакет сразу; возврат по запросу снимает аванс", async () => {
    const pid = await partner();
    await sub(pid, { qty: 10 });                                         // 10 × 199 = 1990 ₽
    await pg`insert into partner_advance (partner_id, kind, amount_kop, note) values (${pid}, 'in', 500000, 'тест')`;
    await R.runSubscriptions({ now: at("2027-02-15"), send });
    const [i] = await invoices(pid);
    expect(i).toMatchObject({ gross: 199000, adv: 199000, sum: 0, status: "paid" });
    expect(await paidQty(pid)).toBe(10);
    expect(await advance(pid)).toBe(301000);                              // 5000 − 1990 = 3010 ₽
    expect(await Y.refundAdvance(pid, 100000_00, "тест")).toEqual({ ok: false, error: "bad_amount" });
    expect(await Y.refundAdvance(pid, 100000, "тест")).toEqual({ ok: true, refundedKop: 100000 });
    expect(await advance(pid)).toBe(201000);
    expect(await Y.refundAdvance(pid, null, "тест")).toEqual({ ok: true, refundedKop: 201000 });
    expect(await advance(pid)).toBe(0);
    expect(await Y.refundAdvance(pid, null, "тест")).toEqual({ ok: false, error: "no_advance" });
  });

  it("меньше счёта — ждём: Пакет не зачислен, письмо Заказчику о доплате; доплата добирает счёт; «наибольшее целое» зачтёт внесённое, остаток — аванс", async () => {
    const pid = await partner();
    await sub(pid, { qty: 250 });                                        // 30 000 ₽
    await R.runSubscriptions({ now: at("2027-02-15"), send });
    const [i] = await invoices(pid);
    mails = [];
    const r1 = await importDocs([{ no: "T30", date: "17.02.2027", sum: "19900.00", purpose: `по счёту ${i!.invoice_no}` }]);
    expect(r1).toMatchObject({ waiting: 1, matched: 0, mailed: 1 });
    expect(mails[0]!.text).toContain("доплатите 10 100 ₽");
    expect(await paidQty(pid)).toBe(0);
    expect((await pg`select status, paid_kop::int as p from partner_sub_invoices where id = ${i!.id}`)[0]).toMatchObject({ status: "open", p: 1990000 });
    expect((await Y.listPayments()).map((x) => [x.status, x.amountKop])).toEqual([["waiting", 1990000]]);
    // админ: наибольшее целое по ступени — 19 900 ₽ → 153 шт. по 130 = 19 890, остаток 10 ₽ в аванс
    expect(await Y.creditLargest(i!.invoice_no as string, "тест")).toEqual({ ok: true, qty: 153, unit: 130, restKop: 1000 });
    expect(await paidQty(pid)).toBe(153);
    expect((await pg`select price_rub::int as p from partner_limit_ledger where partner_id = ${pid} and kind = 'paid'`)[0]!.p).toBe(130);
    expect(await advance(pid)).toBe(1000);
    expect((await invoices(pid))[0]).toMatchObject({ status: "paid", credited_qty: 153 });
    expect(await Y.listPayments()).toEqual([]);
    expect(await Y.creditLargest(i!.invoice_no as string, "тест")).toEqual({ ok: false, error: "not_open" });

    // доплата: второй вариант на другом партнёре — две части дают полную сумму
    const p2 = await partner({ inn: "7707083893" });
    await sub(p2, { qty: 100 });                                         // 13 000 ₽
    await R.runSubscriptions({ now: at("2027-02-15"), send });
    const [j] = await invoices(p2);
    await importDocs([{ no: "T31", date: "17.02.2027", sum: "5000.00", inn: "7707083893", purpose: `сч. ${j!.invoice_no}` }]);
    expect(await paidQty(p2)).toBe(0);
    expect(await importDocs([{ no: "T32", date: "18.02.2027", sum: "8000.00", inn: "7707083893", purpose: `сч. ${j!.invoice_no}` }])).toMatchObject({ matched: 1 });
    expect(await paidQty(p2)).toBe(100);
    expect((await Y.listPayments())).toEqual([]);                        // обе части закрыты
    expect(await Y.creditLargest("нет-такого", "тест")).toEqual({ ok: false, error: "not_open" });
  });

  it("без номера счёта — по коду партнёра и сумме; без кода — по ИНН и сумме; чужой платёж — в «разобрать» и письмо, вручную к счёту или в аванс", async () => {
    const a = await partner({ inn: "7202106387" });
    const b = await partner({ inn: "7707083893" });
    await sub(a, { qty: 100 });
    await sub(b, { qty: 250 });
    await R.runSubscriptions({ now: at("2027-02-15"), send });
    const [ia] = await invoices(a);
    const [ib] = await invoices(b);
    // по коду и сумме (номер счёта потерян, ИНН плательщика — чужой банк-посредник)
    expect(await importDocs([{ no: "T40", date: "16.02.2027", sum: "13000.00", inn: "000000000000", purpose: `Оплата за распознавание, код партнёра RL-${a}` }])).toMatchObject({ matched: 1 });
    expect(await paidQty(a)).toBe(100);
    expect((await pg`select how from partner_bank_payments where doc_no = 'T40'`)[0]!.how).toBe("code");
    // по ИНН и сумме (ни номера, ни кода)
    expect(await importDocs([{ no: "T41", date: "16.02.2027", sum: "30000.00", inn: "7707083893", purpose: "за услуги" }])).toMatchObject({ matched: 1 });
    expect(await paidQty(b)).toBe(250);
    expect((await pg`select how from partner_bank_payments where doc_no = 'T41'`)[0]!.how).toBe("inn");
    // чужой платёж: ИНН не наш клиент, номера и кода нет — в «разобрать», писем нет (не знаем, кому)
    mails = [];
    expect(await importDocs([{ no: "T42", date: "16.02.2027", sum: "777.00", inn: "5003052454", purpose: "прочее" }])).toMatchObject({ unmatched: 1, matched: 0, mailed: 0 });
    expect(mails).toHaveLength(0);
    // знаем партнёра по коду, но сумма не совпала ни с одним открытым счётом — «разобрать» и письмо ему
    await R.runSubscriptions({ now: at("2027-03-15"), send });
    mails = [];
    expect(await importDocs([{ no: "T43", date: "16.03.2027", sum: "12999.00", inn: "000000000000", purpose: `код RL-${a}` }])).toMatchObject({ unmatched: 1, mailed: 1 });
    expect(mails[0]!.to).toBe(`${a}@buh.test`);
    expect(mails[0]!.text).toContain("не смогли сопоставить");
    const list = await Y.listPayments(["unmatched"]);
    expect(list.map((x) => x.docNo).sort()).toEqual(["T42", "T43"]);
    // вручную: T43 к открытому мартовскому счёту a (12 999 < 13 000 — ждём), T42 в аванс b
    const [ia2] = (await invoices(a)).slice(1);
    const t43 = list.find((x) => x.docNo === "T43")!, t42 = list.find((x) => x.docNo === "T42")!;
    expect(await Y.assignPayment(t43.id, ia2!.invoice_no as string, "тест")).toEqual({ ok: true, outcome: "waiting" });
    expect(await Y.paymentToAdvance(t42.id, b, "тест")).toEqual({ ok: true });
    expect(await advance(b)).toBe(77700);
    expect(await Y.paymentToAdvance(t42.id, b, "тест")).toEqual({ ok: false, error: "not_found" });   // второй раз — нельзя
    expect(ia && ib).toBeTruthy();
  });

  it("платёж на нас: списания и чужие получатели из выписки не берутся; не 1С-файл — ошибка", async () => {
    const pid = await partner();
    await sub(pid);
    const r = await importDocs([{ no: "T50", date: "16.02.2027", sum: "100.00", to: "7707083893", purpose: "нам не платят" }]);
    expect(r).toMatchObject({ total: 0, skipped: 1 });
    await expect(Y.importStatement(Buffer.from("просто текст"), { ourInn: OUR_INN, actor: "тест", send })).rejects.toThrow("not_1c");
  });
});
