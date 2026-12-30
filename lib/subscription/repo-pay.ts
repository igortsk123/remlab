// Оплата счетов подписки: выписка банка → зачисление (Приложение № 2, п. 5–7), аванс, «наибольшее целое».
// Сверка по порядку: (1) номер счёта в назначении; (2) код партнёра RL-… и сумма открытого счёта; (3) ИНН плательщика и сумма открытого счёта.
// Совпало — зачисление тем же `topup` (kind paid) по цене счёта; не совпало — в список «разобрать» и письмо Заказчику.
// Деньги сверх счёта — отдельная денежная строка аванса (`partner_advance`), не планировки; следующий счёт подписки уменьшается на неё.
// Повтор той же выписки ничего не зачисляет второй раз: ключ платежа — номер, дата платёжного поручения и ИНН (уникальный индекс).

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { auditInsert } from "@/lib/admin/audit";
import { topup } from "@/lib/partner-api/limit";
import { sendLeadEmail } from "@/lib/leads/mailer";
import { largestForSum } from "@/lib/subscription/price";
import { parsePurpose } from "@/lib/subscription/naznachenie";
import { parseStatement, type BankDoc } from "@/lib/subscription/statement1c";
import { ruDate } from "@/lib/subscription/calendar";
import type { Mailer } from "@/lib/subscription/repo";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];
const rub = (kop: number): string => `${new Intl.NumberFormat("ru-RU", { minimumFractionDigits: kop % 100 ? 2 : 0 }).format(kop / 100).replace(/\u00a0/g, " ")} ₽`;

type Inv = { id: string; partner_id: string; subscription_id: string; qty: number; unit_rub: number; sum_kop: string; paid_kop: string; invoice_no: string; status: "open" | "paid" };
const INV_COLS = sql`id, partner_id, subscription_id, qty, unit_rub, sum_kop::text, paid_kop::text, invoice_no, status`;

/** Зачислить Пакет по счёту (один раз: счёт должен быть открыт) — `topup` по цене счёта, счёт закрывается. */
export async function creditInvoiceTx(tx: Tx, invoiceId: number, qty?: number, unitRub?: number): Promise<boolean> {
  const [i] = await q<Inv>(tx, sql`select ${INV_COLS} from partner_sub_invoices where id = ${invoiceId} and status = 'open' for update`);
  if (!i) return false;
  const n = qty ?? i.qty, unit = unitRub ?? i.unit_rub;
  await topup(i.partner_id, "paid", n, unit, `счёт подписки № ${i.invoice_no}`, tx);
  await tx.execute(sql`update partner_sub_invoices set status = 'paid', credited_qty = ${n}, paid_at = now(), paid_kop = greatest(paid_kop, sum_kop) where id = ${invoiceId}`);
  return true;
}

export const advanceBalance = async (partnerId: string, ex: Pick<Tx, "execute"> = db()): Promise<number> =>
  Math.max(0, Number((await q<{ n: string }>(ex, sql`select coalesce(sum(amount_kop), 0)::text as n from partner_advance where partner_id = ${partnerId}`))[0]!.n));

const addAdvance = (tx: Tx, partnerId: string, kop: number, paymentId: number | null, invoiceId: number | null, note: string) =>
  tx.execute(sql`insert into partner_advance (partner_id, kind, amount_kop, payment_id, invoice_id, note) values (${partnerId}, 'in', ${kop}, ${paymentId}, ${invoiceId}, ${note})`);

type Pay = { id: string; amount_kop: string; purpose: string; payer_inn: string; status: string; invoice_id: string | null };

/** Найти счёт по порядку п. 6: номер → код и сумма → ИНН и сумма. */
async function findInvoice(tx: Tx, p: Pay): Promise<{ inv: Inv; how: "number" | "code" | "inn" } | { partnerId: string | null }> {
  const { invoiceNo, code } = parsePurpose(p.purpose);
  const amount = Number(p.amount_kop);
  if (invoiceNo) {
    const [i] = await q<Inv>(tx, sql`select ${INV_COLS} from partner_sub_invoices where invoice_no = ${invoiceNo} and status = 'open' for update`);
    if (i) return { inv: i, how: "number" };
  }
  let partnerId: string | null = null;
  if (code) {
    const [pt] = await q<{ id: string }>(tx, sql`select id from partners where lower(id) = ${code}`);
    partnerId = pt?.id ?? null;
    if (partnerId) {
      const [i] = await q<Inv>(tx, sql`select ${INV_COLS} from partner_sub_invoices where partner_id = ${partnerId} and status = 'open' and sum_kop = ${amount} order by id limit 1 for update`);
      if (i) return { inv: i, how: "code" };
    }
  }
  if (p.payer_inn) {
    const ps = await q<{ id: string }>(tx, sql`select id from partners where inn = ${p.payer_inn}`);
    if (ps.length === 1) partnerId ??= ps[0]!.id;
    for (const pt of ps) {
      const [i] = await q<Inv>(tx, sql`select ${INV_COLS} from partner_sub_invoices where partner_id = ${pt.id} and status = 'open' and sum_kop = ${amount} order by id limit 1 for update`);
      if (i) return { inv: i, how: "inn" };
    }
  }
  return { partnerId };
}

export type PayOutcome = "matched" | "waiting" | "unmatched";

/** Платёж `p` — к счёту `inv`: хватает → зачислить Пакет (лишнее — в аванс), не хватает → платёж ждёт, сумма копится на счёте. */
async function applyToInvoice(tx: Tx, p: Pay, inv: Inv, how: "number" | "code" | "inn" | "manual"): Promise<{ outcome: "matched" | "waiting"; paidKop: number; sumKop: number }> {
  const sum = Number(inv.sum_kop);
  const total = Number(inv.paid_kop) + Number(p.amount_kop);
  if (total >= sum) {
    await creditInvoiceTx(tx, Number(inv.id));
    await tx.execute(sql`update partner_sub_invoices set paid_kop = ${total} where id = ${Number(inv.id)}`);
    if (total > sum) await addAdvance(tx, inv.partner_id, total - sum, Number(p.id), Number(inv.id), `сверх счёта № ${inv.invoice_no}`);
    await tx.execute(sql`update partner_bank_payments set status = 'matched', partner_id = ${inv.partner_id}, invoice_id = ${Number(inv.id)}, how = ${how} where id = ${Number(p.id)}`);
    await tx.execute(sql`update partner_bank_payments set status = 'matched' where invoice_id = ${Number(inv.id)} and status = 'waiting'`);
    return { outcome: "matched", paidKop: total, sumKop: sum };
  }
  await tx.execute(sql`update partner_sub_invoices set paid_kop = ${total} where id = ${Number(inv.id)}`);
  await tx.execute(sql`update partner_bank_payments set status = 'waiting', partner_id = ${inv.partner_id}, invoice_id = ${Number(inv.id)}, how = ${how} where id = ${Number(p.id)}`);
  return { outcome: "waiting", paidKop: total, sumKop: sum };
}

export type ImportResult = { total: number; duplicates: number; matched: number; waiting: number; unmatched: number; skipped: number; mailed: number };

/** Почта Заказчика для письма о платеже: подписка (почта для счетов), иначе почта партнёра. */
async function partnerEmail(partnerId: string): Promise<{ name: string; email: string | null } | null> {
  const [r] = await rows<{ name: string; email: string | null }>(sql`select p.name, coalesce((select invoice_email from partner_subscriptions s where s.partner_id = p.id order by (status = 'active') desc, id desc limit 1), p.email) as email from partners p where p.id = ${partnerId}`);
  return r ?? null;
}

/** Выписка банка → платежи → зачисление. Повторная загрузка той же выписки ничего не меняет (дубли — в счётчик `duplicates`). */
export async function importStatement(file: Uint8Array | string, o: { ourInn: string; actor: string; send?: Mailer }): Promise<ImportResult> {
  const send = o.send ?? sendLeadEmail;
  const st = parseStatement(file, o.ourInn);
  const r: ImportResult = { total: st.docs.length, duplicates: 0, matched: 0, waiting: 0, unmatched: 0, skipped: st.skipped, mailed: 0 };
  const notes: { partnerId: string | null; doc: BankDoc; outcome: PayOutcome; invoiceNo?: string; paidKop?: number; sumKop?: number }[] = [];
  for (const doc of st.docs) {
    const res = await db().transaction(async (tx) => {
      const [ins] = await q<Pay>(tx, sql`insert into partner_bank_payments (doc_no, doc_date, payer_inn, payer_name, amount_kop, purpose)
        values (${doc.docNo}, ${doc.docDate}::date, ${doc.payerInn}, ${doc.payerName || null}, ${doc.amountKop}, ${doc.purpose})
        on conflict (doc_no, doc_date, payer_inn) do nothing returning id, amount_kop::text, purpose, payer_inn, status, invoice_id`);
      if (!ins) return "dup" as const;
      const f = await findInvoice(tx, ins);
      if ("inv" in f) {
        const a = await applyToInvoice(tx, ins, f.inv, f.how);
        // «кто загрузил выписку» — в той же транзакции, что и зачисление (Z130-n2 В3)
        await tx.execute(auditInsert("subscription.statement", f.inv.partner_id, { paymentId: Number(ins.id), docNo: doc.docNo, amountKop: doc.amountKop, invoiceNo: f.inv.invoice_no, how: f.how, outcome: a.outcome }, o.actor));
        return { outcome: a.outcome, partnerId: f.inv.partner_id, invoiceNo: f.inv.invoice_no, paidKop: a.paidKop, sumKop: a.sumKop };
      }
      if (f.partnerId) await tx.execute(sql`update partner_bank_payments set partner_id = ${f.partnerId} where id = ${Number(ins.id)}`);
      return { outcome: "unmatched" as const, partnerId: f.partnerId };
    });
    if (res === "dup") { r.duplicates++; continue; }
    r[res.outcome]++;
    notes.push({ doc, ...res });
  }
  await db().execute(auditInsert("subscription.statement.file", null, { total: r.total, duplicates: r.duplicates, matched: r.matched, waiting: r.waiting, unmatched: r.unmatched, skipped: r.skipped }, o.actor));
  for (const n of notes) {
    if (n.outcome === "matched" || !n.partnerId) continue;
    const pt = await partnerEmail(n.partnerId);
    if (!pt?.email) continue;
    const head = `Платёж ${rub(n.doc.amountKop)} от ${ruDate(n.doc.docDate)} (п/п № ${n.doc.docNo})`;
    const text = n.outcome === "waiting"
      ? `Здравствуйте!\n\n${head} получен по счёту № ${n.invoiceNo}, но сумма меньше счёта: оплачено ${rub(n.paidKop!)} из ${rub(n.sumKop!)}. Планировки зачислим, когда счёт будет оплачен полностью — доплатите ${rub(n.sumKop! - n.paidKop!)}. Если нужно зачесть то, что уже внесено, — напишите нам: зачтём наибольшее целое число планировок по сетке цен, остаток останется авансом.\n\nremont-lab`
      : `Здравствуйте!\n\n${head} получен, но мы не смогли сопоставить его с вашим счётом (сумма или назначение платежа не совпали). Проверьте, пожалуйста, по какому счёту платили, и ответьте на это письмо — мы зачтём платёж вручную.\n\nremont-lab`;
    if (await send(pt.email, `remont-lab: платёж по счёту — нужна проверка`, text).catch(() => false)) r.mailed++;
  }
  return r;
}

export type PaymentRow = { id: number; docNo: string; docDate: string; amountKop: number; payerInn: string; payerName: string | null; purpose: string; status: PayOutcome; partnerId: string | null; invoiceNo: string | null; how: string | null };

/** Список платежей из выписки: по умолчанию «разобрать» (не совпали) и «ждём доплату». */
export async function listPayments(statuses: PayOutcome[] = ["unmatched", "waiting"]): Promise<PaymentRow[]> {
  const rs = await rows<{ id: string; doc_no: string; d: string; amount_kop: string; payer_inn: string; payer_name: string | null; purpose: string; status: PayOutcome; partner_id: string | null; invoice_no: string | null; how: string | null }>(sql`
    select b.id, b.doc_no, to_char(b.doc_date, 'YYYY-MM-DD') as d, b.amount_kop::text, b.payer_inn, b.payer_name, b.purpose, b.status, b.partner_id, i.invoice_no, b.how
    from partner_bank_payments b left join partner_sub_invoices i on i.id = b.invoice_id where b.status in (${sql.join(statuses.map((s) => sql`${s}`), sql`, `)}) order by b.id desc limit 500`);
  return rs.map((x) => ({ id: Number(x.id), docNo: x.doc_no, docDate: x.d, amountKop: Number(x.amount_kop), payerInn: x.payer_inn, payerName: x.payer_name, purpose: x.purpose, status: x.status, partnerId: x.partner_id, invoiceNo: x.invoice_no, how: x.how }));
}

export type ManualError = "not_found" | "not_open" | "bad_amount" | "nothing_paid" | "too_little";

/** Вручную: платёж из «разобрать» — к счёту (по номеру). Дальше как обычно: хватает — зачёт, лишнее — аванс, не хватает — ждём. */
export async function assignPayment(paymentId: number, invoiceNo: string, actor: string): Promise<{ ok: true; outcome: "matched" | "waiting" } | { ok: false; error: ManualError }> {
  return db().transaction(async (tx) => {
    const [p] = await q<Pay>(tx, sql`select id, amount_kop::text, purpose, payer_inn, status, invoice_id from partner_bank_payments where id = ${paymentId} and status = 'unmatched' for update`);
    if (!p) return { ok: false as const, error: "not_found" as const };
    const [i] = await q<Inv>(tx, sql`select ${INV_COLS} from partner_sub_invoices where invoice_no = ${invoiceNo} and status = 'open' for update`);
    if (!i) return { ok: false as const, error: "not_open" as const };
    const a = await applyToInvoice(tx, p, i, "manual");
    await tx.execute(auditInsert("subscription.assign", i.partner_id, { paymentId: Number(p.id), amountKop: Number(p.amount_kop), invoiceNo: i.invoice_no, outcome: a.outcome }, actor));
    return { ok: true as const, outcome: a.outcome };
  });
}

/** Вручную: платёж из «разобрать» целиком — в аванс партнёра (чей — известно админу). */
export async function paymentToAdvance(paymentId: number, partnerId: string, actor: string): Promise<{ ok: true } | { ok: false; error: "not_found" | "no_partner" }> {
  return db().transaction(async (tx) => {
    const [p] = await q<Pay>(tx, sql`select id, amount_kop::text, purpose, payer_inn, status, invoice_id from partner_bank_payments where id = ${paymentId} and status = 'unmatched' for update`);
    if (!p) return { ok: false as const, error: "not_found" as const };
    if ((await q(tx, sql`select 1 from partners where id = ${partnerId}`)).length === 0) return { ok: false as const, error: "no_partner" as const };
    await addAdvance(tx, partnerId, Number(p.amount_kop), Number(p.id), null, "платёж из выписки, зачтён вручную");
    await tx.execute(sql`update partner_bank_payments set status = 'matched', partner_id = ${partnerId}, how = 'manual' where id = ${Number(p.id)}`);
    await tx.execute(auditInsert("subscription.to_advance", partnerId, { paymentId: Number(p.id), amountKop: Number(p.amount_kop) }, actor));
    return { ok: true as const };
  });
}

/** «Наибольшее целое по ступени» (п. 7): по счёту, оплаченному не полностью, зачесть то, что внесено, наибольшим целым числом планировок; остаток — в аванс. */
export async function creditLargest(invoiceNo: string, actor: string): Promise<{ ok: true; qty: number; unit: number; restKop: number } | { ok: false; error: ManualError }> {
  return db().transaction(async (tx) => {
    const [i] = await q<Inv>(tx, sql`select ${INV_COLS} from partner_sub_invoices where invoice_no = ${invoiceNo} and status = 'open' for update`);
    if (!i) return { ok: false as const, error: "not_open" as const };
    const paid = Number(i.paid_kop);
    if (paid <= 0) return { ok: false as const, error: "nothing_paid" as const };
    const best = largestForSum(paid);
    if (!best) return { ok: false as const, error: "too_little" as const };
    await creditInvoiceTx(tx, Number(i.id), best.qty, best.unit);
    await tx.execute(sql`update partner_sub_invoices set paid_kop = ${paid} where id = ${Number(i.id)}`);
    if (best.restKop > 0) await addAdvance(tx, i.partner_id, best.restKop, null, Number(i.id), `остаток после зачёта ${best.qty} шт. по счёту № ${i.invoice_no}`);
    await tx.execute(sql`update partner_bank_payments set status = 'matched' where invoice_id = ${Number(i.id)} and status = 'waiting'`);
    await tx.execute(auditInsert("subscription.largest", i.partner_id, { invoiceNo: i.invoice_no, paidKop: paid, sumKop: Number(i.sum_kop), qty: best.qty, unit: best.unit, restKop: best.restKop }, actor));
    return { ok: true as const, qty: best.qty, unit: best.unit, restKop: best.restKop };
  });
}

/** Возврат аванса по запросу клиента (в течение 10 рабочих дней — деньги отправляет бухгалтер; здесь — снять строку аванса). */
export async function refundAdvance(partnerId: string, amountKop: number | null, actor: string, note = "возврат по запросу"): Promise<{ ok: true; refundedKop: number } | { ok: false; error: "bad_amount" | "no_advance" }> {
  return db().transaction(async (tx) => {
    await tx.execute(sql`select 1 from partners where id = ${partnerId} for update`);
    const bal = await advanceBalance(partnerId, tx);
    if (bal <= 0) return { ok: false as const, error: "no_advance" as const };
    const kop = amountKop ?? bal;
    if (!Number.isInteger(kop) || kop < 1 || kop > bal) return { ok: false as const, error: "bad_amount" as const };
    await tx.execute(sql`insert into partner_advance (partner_id, kind, amount_kop, note) values (${partnerId}, 'refund', ${-kop}, ${note})`);
    await tx.execute(auditInsert("subscription.refund", partnerId, { refundedKop: kop, balanceBeforeKop: bal, note }, actor));
    return { ok: true as const, refundedKop: kop };
  });
}
