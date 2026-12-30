// Подписка: заявка, подтверждение, изменение и отмена, ежемесячный счёт (Приложение № 2 к договору; владелец TG 5589/5594).
// Подписка — удобство клиента: статус только «действует» / «отменена» (по заявке клиента). Неоплата ничего не меняет: счёт подписки
// НЕ отменяет прежние, автопаузы нет, пакет в долг не выдаётся (зачисляет только оплата — `repo-pay.ts`).

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { auditInsert } from "@/lib/admin/audit";
import { sendLeadEmail, type MailAttachment } from "@/lib/leads/mailer";
import { MAX_SIZE, num } from "@/lib/admin/partners-view";
import { uslugaName } from "@/lib/lk/limit-view";
import { NO_CONTRACT, dogovorOf } from "@/lib/partner/dogovor";
import { ADMIN_TG_CHAT, ADMIN_TG_TOKEN, tgSend } from "@/lib/leads/tg";
import { checkBuyer, type Buyer, type BuyerError } from "@/lib/lk/buyer";
import { addDays, addMonths, invoiceDate, moscowToday, monthOf, shiftBusinessDays, validDate } from "@/lib/subscription/calendar";
import { subPrice } from "@/lib/subscription/price";
import { paymentPurpose, rlCode } from "@/lib/subscription/naznachenie";
import { MAIL_PDF_MAX, confirmationMail, invoiceFileName, invoiceMail, subNumber } from "@/lib/subscription/mail";
import { SUB_TERMS } from "@/lib/subscription/terms";

export type Mailer = (to: string, subject: string, text: string, attachments?: MailAttachment[]) => Promise<boolean>;
type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

const EMAIL = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
export type Source = "cabinet" | "admin" | "email";

export type Sub = {
  id: number; partner_id: string; qty: number; day: number; first_month: string; invoice_email: string; edo_operator: string | null; edo_id: string | null;
  status: "active" | "cancelled"; source: Source; requested_at: string; confirmed_at: string | null; cancelled_from: string | null;
};
export type Change = { id: number; from_month: string; qty: number | null; day: number | null; invoice_email: string | null; cancel: boolean };
export type Params = { qty: number; day: number; email: string; cancelled: boolean };

const SUB_COLS = sql`id, partner_id, qty, day, to_char(first_month, 'YYYY-MM-DD') as first_month, invoice_email, edo_operator, edo_id, status, source,
  to_char(requested_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as requested_at, to_char(confirmed_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as confirmed_at,
  to_char(cancelled_from, 'YYYY-MM-DD') as cancelled_from`;
const CH_COLS = sql`id, to_char(from_month, 'YYYY-MM-DD') as from_month, qty, day, invoice_email, cancel`;

/** Параметры подписки для счёта месяца `month`: основа + изменения, у которых `from_month` не позже этого месяца (по порядку). */
export function paramsFor(sub: Pick<Sub, "qty" | "day" | "invoice_email">, changes: Change[], month: string): Params {
  const p: Params = { qty: sub.qty, day: sub.day, email: sub.invoice_email, cancelled: false };
  for (const c of [...changes].sort((a, b) => (a.from_month < b.from_month ? -1 : a.from_month > b.from_month ? 1 : a.id - b.id))) {
    if (c.from_month > month) break;
    if (c.qty != null) p.qty = c.qty;
    if (c.day != null) p.day = c.day;
    if (c.invoice_email) p.email = c.invoice_email;
    if (c.cancel) p.cancelled = true;
  }
  return p;
}

/** Ближайший невыставленный счёт: месяц и дата (не раньше `today`; просроченный невыставленный идёт «сегодня»). Нет — подписка кончилась. */
export function nextInvoice(sub: Pick<Sub, "qty" | "day" | "invoice_email" | "first_month">, changes: Change[], invoiced: Set<string>, today: string): { month: string; date: string } | null {
  for (let i = 0, m = sub.first_month; i < 60; i++, m = addMonths(m, 1)) {
    const p = paramsFor(sub, changes, m);
    if (p.cancelled) return null;
    if (invoiced.has(m)) continue;
    const d = invoiceDate(m, p.day);
    return { month: m, date: d < today ? today : d };
  }
  return null;
}

export type RequestIn = {
  partnerId: string; qty: unknown; day: unknown; firstMonth: unknown; invoiceEmail: unknown; edoOperator?: unknown; edoId?: unknown;
  source: Source; staffId?: number | null; buyer?: { name?: unknown; inn?: unknown; kpp?: unknown } | null;
  contractNo?: unknown; contractDate?: unknown; now?: Date;
  /** «Кто сделал» для журнала «Админ» (`admin_audit_log.actor`): ручки Админа обязаны передать, кабинет — нет (там «кто» — `staffId` в самой строке). */
  actor?: string;
};
export type SubError = "not_found" | "bad_qty" | "bad_day" | "bad_month" | "bad_email" | "bad_edo" | "first_in_past" | "exists" | "buyer_required" | "bad_contract" | typeof NO_CONTRACT | BuyerError;

const cleanEdo = (v: unknown): string | null | undefined => {
  if (v == null || v === "") return null;
  if (typeof v !== "string") return undefined;
  const t = v.trim();
  return t.length <= 60 && !/[\u0000-\u001f<>]/.test(t) ? t || null : undefined;
};
export const isQty = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 1 && v <= MAX_SIZE;
export const isDay = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= SUB_TERMS.dayMin && v <= SUB_TERMS.dayMax;
/** «2027-01» или «2027-01-15» → «2027-01-01»; иначе null. */
export const asMonth = (v: unknown): string | null => {
  if (typeof v !== "string") return null;
  const m = /^(\d{4}-\d{2})(?:-\d{2})?$/.exec(v.trim());
  return m && validDate(`${m[1]}-01`) ? `${m[1]}-01` : null;
};

/** Заявка на подписку (кабинет, окно «Админ» из письма): строка подписки без подтверждения. У партнёра одна действующая. */
export async function requestSubscription(i: RequestIn): Promise<{ ok: true; id: number } | { ok: false; error: SubError }> {
  if (!isQty(i.qty)) return { ok: false, error: "bad_qty" };
  if (!isDay(i.day)) return { ok: false, error: "bad_day" };
  const month = asMonth(i.firstMonth);
  if (!month) return { ok: false, error: "bad_month" };
  const email = typeof i.invoiceEmail === "string" ? i.invoiceEmail.trim() : "";
  if (!EMAIL.test(email) || email.length > 120) return { ok: false, error: "bad_email" };
  const op = cleanEdo(i.edoOperator), eid = cleanEdo(i.edoId);
  if (op === undefined || eid === undefined) return { ok: false, error: "bad_edo" };
  const today = moscowToday(i.now);
  if (invoiceDate(month, i.day) < today) return { ok: false, error: "first_in_past" };
  let buyer: Buyer | null = null;
  if (i.buyer && (i.buyer.name || i.buyer.inn)) {
    const b = checkBuyer(i.buyer);
    if (!b.ok) return { ok: false, error: b.error };
    buyer = b.buyer;
  }
  // номер договора партнёр в кабинете не пишет (Z179, ❓19): из заявки кабинета он игнорируется; вносит админ или разбор подписанного договора
  const cno = i.source !== "cabinet" && typeof i.contractNo === "string" ? i.contractNo.trim() : "";
  const cdate = i.source !== "cabinet" && typeof i.contractDate === "string" ? i.contractDate.trim() : "";
  if ((cno && (cno.length > 40 || /[\u0000-\u001f<>]/.test(cno))) || (cdate && !validDate(cdate)) || (cdate && !cno)) return { ok: false, error: "bad_contract" };
  return db().transaction(async (tx) => {
    const [p] = await q<{ legal_name: string | null; inn: string | null; contract_no: string | null; contract_date: string | null }>(tx,
      sql`select legal_name, inn, contract_no, to_char(contract_date, 'YYYY-MM-DD') as contract_date from partners where id = ${i.partnerId} for update`);
    if (!p) return { ok: false as const, error: "not_found" as const };
    // Подписка — только по договору (Z179, ❓467): правило одно, `lib/partner/dogovor.ts`; номер из письма админа (cno) считается до записи
    if (!(cno ? dogovorOf(cno, cdate || null) : dogovorOf(p.contract_no, p.contract_date))) return { ok: false as const, error: NO_CONTRACT };
    if (!buyer && !(p.legal_name && p.inn)) return { ok: false as const, error: "buyer_required" as const };
    const [live] = await q<{ n: number }>(tx, sql`select count(*)::int as n from partner_subscriptions where partner_id = ${i.partnerId} and status = 'active'`);
    if (live!.n > 0) return { ok: false as const, error: "exists" as const };
    if (buyer) await tx.execute(sql`update partners set legal_name = ${buyer.name}, inn = ${buyer.inn}, kpp = ${buyer.kpp || null} where id = ${i.partnerId}`);
    if (cno) await tx.execute(sql`update partners set contract_no = ${cno}, contract_date = ${cdate || null}::date where id = ${i.partnerId}`);
    const [r] = await q<{ id: string }>(tx, sql`insert into partner_subscriptions (partner_id, qty, day, first_month, invoice_email, edo_operator, edo_id, source, staff_id, requested_at)
      values (${i.partnerId}, ${i.qty}, ${i.day}, ${month}::date, ${email}, ${op}, ${eid}, ${i.source}, ${i.staffId ?? null}, ${(i.now ?? new Date()).toISOString()})
      returning id`);
    if (i.actor) await tx.execute(auditInsert("subscription.create", i.partnerId, { subscriptionId: Number(r!.id), qty: i.qty, day: i.day, firstMonth: month, source: i.source }, i.actor));
    return { ok: true as const, id: Number(r!.id) };
  });
}

/** Подтверждение (п. 2): подписка действует с этого момента; письмо с номером, объёмом, ценой ступени, суммой, числом и первым счётом — сразу. */
export async function confirmSubscription(id: number, o: { now?: Date; send?: Mailer } = {}): Promise<{ ok: true; mailed: boolean; firstInvoice: string } | { ok: false; error: "not_found" | "already" }> {
  const now = o.now ?? new Date();
  const [s] = await rows<Sub & { name: string }>(sql`select ${SUB_COLS}, (select name from partners where id = partner_id) as name from partner_subscriptions where id = ${id}`);
  if (!s) return { ok: false, error: "not_found" };
  const upd = await rows<{ id: string }>(sql`update partner_subscriptions set confirmed_at = ${now.toISOString()} where id = ${id} and confirmed_at is null and status = 'active' returning id`);
  if (upd.length === 0) return { ok: false, error: "already" };
  const first = invoiceDate(s.first_month, s.day);
  const { unit, sum } = subPrice(s.qty);
  const m = confirmationMail({ id: s.id, partnerName: s.name, partnerId: s.partner_id, qty: s.qty, unit, sum, day: s.day, firstInvoice: first });
  const mailed = await (o.send ?? sendLeadEmail)(s.invoice_email, m.subject, m.text).catch(() => false);
  return { ok: true, mailed, firstInvoice: first };
}

export type ChangeIn = { subscriptionId: number; partnerId: string; qty?: unknown; day?: unknown; invoiceEmail?: unknown; cancel?: boolean; source: Source; staffId?: number | null; now?: Date; send?: Mailer; actor?: string };
export type ChangeResult = { ok: true; fromMonth: string; effectiveDate: string; mailed: boolean } | { ok: false; error: "not_found" | "bad_qty" | "bad_day" | "bad_email" | "nothing" | "not_active" };

/** Изменение объёма/числа/почты или отмена (п. 4): заявка не позднее чем за 5 рабочих дней до ближайшего счёта действует с него, позже — со следующего. */
export async function changeSubscription(i: ChangeIn): Promise<ChangeResult> {
  const now = i.now ?? new Date();
  const today = moscowToday(now);
  const patch: { qty?: number; day?: number; email?: string } = {};
  if (i.qty !== undefined) { if (!isQty(i.qty)) return { ok: false, error: "bad_qty" }; patch.qty = i.qty; }
  if (i.day !== undefined) { if (!isDay(i.day)) return { ok: false, error: "bad_day" }; patch.day = i.day; }
  if (i.invoiceEmail !== undefined) {
    const e = typeof i.invoiceEmail === "string" ? i.invoiceEmail.trim() : "";
    if (!EMAIL.test(e) || e.length > 120) return { ok: false, error: "bad_email" };
    patch.email = e;
  }
  if (!i.cancel && Object.keys(patch).length === 0) return { ok: false, error: "nothing" };
  const done = await db().transaction(async (tx) => {
    const [s] = await q<Sub & { name: string }>(tx, sql`select ${SUB_COLS}, (select name from partners where id = partner_id) as name from partner_subscriptions
      where id = ${i.subscriptionId} and partner_id = ${i.partnerId} for update`);
    if (!s) return "not_found" as const;
    if (s.status !== "active") return "not_active" as const;
    const changes = await q<Change>(tx, sql`select ${CH_COLS} from partner_subscription_changes where subscription_id = ${s.id}`);
    const invoiced = new Set((await q<{ m: string }>(tx, sql`select to_char(month, 'YYYY-MM-DD') as m from partner_sub_invoices where subscription_id = ${s.id}`)).map((r) => r.m));
    const next = nextInvoice(s, changes, invoiced, today);
    if (!next) return "not_active" as const;
    const deadline = shiftBusinessDays(next.date, -SUB_TERMS.changeBusinessDays);
    let fromMonth = today <= deadline ? next.month : addMonths(next.month, 1);
    // новое число могло бы выставить счёт «вчера» — тогда со следующего месяца
    const after = (m: string) => paramsFor(s, [...changes, { id: 1e12, from_month: m, qty: patch.qty ?? null, day: patch.day ?? null, invoice_email: patch.email ?? null, cancel: !!i.cancel }], m);
    if (!i.cancel && invoiceDate(fromMonth, after(fromMonth).day) < today) fromMonth = addMonths(fromMonth, 1);
    await tx.execute(sql`insert into partner_subscription_changes (subscription_id, requested_at, from_month, qty, day, invoice_email, cancel, source, staff_id)
      values (${s.id}, ${now.toISOString()}, ${fromMonth}::date, ${patch.qty ?? null}, ${patch.day ?? null}, ${patch.email ?? null}, ${!!i.cancel}, ${i.source}, ${i.staffId ?? null})`);
    const pa = after(fromMonth);
    if (i.actor) await tx.execute(auditInsert(i.cancel ? "subscription.cancel" : "subscription.change", i.partnerId, { subscriptionId: s.id, fromMonth, qty: patch.qty ?? null, day: patch.day ?? null, emailChanged: patch.email !== undefined, source: i.source }, i.actor));
    return { s, fromMonth, pa, date: invoiceDate(fromMonth, pa.day) };
  });
  if (typeof done === "string") return { ok: false, error: done };
  const { unit, sum } = subPrice(done.pa.qty);
  const m = confirmationMail({ id: done.s.id, partnerName: done.s.name, partnerId: done.s.partner_id, qty: done.pa.qty, unit, sum, day: done.pa.day, firstInvoice: done.date, changeFrom: done.date, cancel: !!i.cancel });
  const mailed = await (i.send ?? sendLeadEmail)(done.pa.email, m.subject, m.text).catch(() => false);
  return { ok: true, fromMonth: done.fromMonth, effectiveDate: done.date, mailed };
}

export type Buyerish = { name: string; inn: string; kpp: string | null };

type Issued = { id: number; subscriptionId: number; partnerName: string; email: string; invoiceNo: string; invoiceDate: string; qty: number; sumKop: number; advanceKop: number; purpose: string; credited: boolean };

/** Счёт подписки на месяц `month` (транзакция вызывающего держит строку подписки). null — не пора, уже выставлен, отменена или нет данных покупателя. */
async function issueOne(tx: Tx, s: Sub, month: string, today: string): Promise<Issued | "no_buyer" | typeof NO_CONTRACT | null> {
  const changes = await q<Change>(tx, sql`select ${CH_COLS} from partner_subscription_changes where subscription_id = ${s.id}`);
  const p = paramsFor(s, changes, month);
  if (p.cancelled || month < s.first_month) return null;
  const date = invoiceDate(month, p.day);
  if (date > today) return null;
  if ((await q<{ n: number }>(tx, sql`select count(*)::int as n from partner_sub_invoices where subscription_id = ${s.id} and month = ${month}::date`))[0]!.n > 0) return null;
  const [pt] = await q<{ name: string; legal_name: string | null; inn: string | null; kpp: string | null; contract_no: string | null; contract_date: string | null }>(tx,
    sql`select name, legal_name, inn, kpp, contract_no, to_char(contract_date, 'YYYY-MM-DD') as contract_date from partners where id = ${s.partner_id}`);
  if (!pt || !pt.legal_name || !pt.inn) return "no_buyer";
  // Месячный счёт без договора не выписываем (Z179, ❓20): ничего не пишем — как только номер внесут, ближайший запуск выпишет; админу — ❗ (см. runSubscriptions)
  const dogovor = dogovorOf(pt.contract_no, pt.contract_date);
  if (!dogovor) return NO_CONTRACT;
  const { unit, sum } = subPrice(p.qty);
  const grossKop = sum * 100;
  // Z130-n2 В4: аванс читаем и списываем под ТЕМ ЖЕ замком партнёра, что у `refundAdvance`: иначе возврат между чтением и записью — аванс зачтён в счёт и возвращён.
  // Порядок замков везде один: подписка → партнёр; остальные берут только партнёра или счёт, цикла нет.
  await tx.execute(sql`select 1 from partners where id = ${s.partner_id} for update`);
  const [adv] =await q<{ n: string }>(tx, sql`select coalesce(sum(amount_kop), 0)::text as n from partner_advance where partner_id = ${s.partner_id}`);
  const advanceKop = Math.min(Math.max(Number(adv!.n), 0), grossKop);
  const sumKop = grossKop - advanceKop;
  const { nastrojkiScheta, nomerScheta, schetPartneru } = await import("@/lib/partner/schet");
  const [seq] = await q<{ n: number }>(tx, sql`select nextval('partner_invoice_seq')::int as n`);
  const poryadkovyj = nastrojkiScheta().nomer.nachalo - 1 + seq!.n;
  const nomer = nomerScheta(poryadkovyj, today);
  const purpose = paymentPurpose({ invoiceNo: nomer, invoiceDate: today, contractNo: pt.contract_no, contractDate: pt.contract_date, partnerId: s.partner_id, qty: p.qty });
  const osnovanie = dogovor.osnovanie;
  const usluga = uslugaName(p.qty);   // одно название на разовый счёт, счёт подписки и УПД (usloviya.json)
  const pdf = await schetPartneru({
    poryadkovyj, data: today,
    pokupatel: { nazvanie: pt.legal_name, inn: pt.inn, ...(pt.kpp ? { kpp: pt.kpp } : {}) },
    pozicii: advanceKop > 0
      ? [{ nazvanie: `${usluga}: ${p.qty} шт. по ${unit} ₽, за вычетом аванса ${num(advanceKop / 100)} ₽`, kolvo: 1, ed: "усл", cena: sumKop / 100 }]
      : [{ nazvanie: usluga, kolvo: p.qty, ed: "шт", cena: unit }],
    osnovanie,   // тот же текст и формат даты, что у разового счёта («Договор № 12 от 25 декабря 2026 г.»)
    usloviya: [`Подписка ${subNumber(s.id)}. Оплатить в течение ${SUB_TERMS.payBusinessDays} рабочих дней.`, `Назначение платежа: ${purpose}`, `Код партнёра: ${rlCode(s.partner_id)}`],
  });
  const [row] = await q<{ id: string }>(tx, sql`insert into partner_sub_invoices (subscription_id, partner_id, month, qty, unit_rub, gross_kop, advance_kop, sum_kop, invoice_no, invoice_date, purpose, invoice_pdf)
    values (${s.id}, ${s.partner_id}, ${month}::date, ${p.qty}, ${unit}, ${grossKop}, ${advanceKop}, ${sumKop}, ${nomer}, ${today}::date, ${purpose}, ${pdf}) returning id`);
  const id = Number(row!.id);
  if (advanceKop > 0) await tx.execute(sql`insert into partner_advance (partner_id, kind, amount_kop, invoice_id, note) values (${s.partner_id}, 'used', ${-advanceKop}, ${id}, ${`зачтён в счёт № ${nomer}`})`);
  let credited = false;
  if (sumKop === 0) {   // аванс покрыл счёт целиком — пакет зачисляется сразу
    const { creditInvoiceTx } = await import("@/lib/subscription/repo-pay");
    await creditInvoiceTx(tx, id, p.qty);
    credited = true;
  }
  return { id, subscriptionId: s.id, partnerName: pt.name, email: p.email, invoiceNo: nomer, invoiceDate: today, qty: p.qty, sumKop, advanceKop, purpose, credited };
}

/** ❗ про подписки без договора — раз в сутки (Москва, 9:00–9:09; таймер зовёт раз в 10 минут), а не каждые 10 минут. */
const alertWindow = (now: Date): boolean => {
  const t = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/Moscow", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).format(now);
  return t.startsWith("09:0");
};

export type RunResult = { cancelled: number; issued: number; noBuyer: number; noContract: number; mailed: number; mailFailed: number };

/** Суточный запуск (таймер сигналов): отмены, вступившие в силу; счета тем, у кого сегодня число (или оно было в выходной); повтор писем. Повторный запуск в тот же день второй счёт не создаёт. */
export async function runSubscriptions(o: { now?: Date; send?: Mailer; alert?: boolean; notify?: (text: string) => unknown } = {}): Promise<RunResult> {
  const now = o.now ?? new Date();
  const today = moscowToday(now);
  const send = o.send ?? sendLeadEmail;
  const r: RunResult = { cancelled: 0, issued: 0, noBuyer: 0, noContract: 0, mailed: 0, mailFailed: 0 };
  const noContract = new Set<string>();
  const cancelled = await rows<{ id: string }>(sql`update partner_subscriptions s set status = 'cancelled', cancelled_from = c.fm
    from (select subscription_id, min(from_month) as fm from partner_subscription_changes where cancel group by 1) c
    where s.id = c.subscription_id and s.status = 'active' and c.fm <= ${monthOf(today)}::date returning s.id`);
  r.cancelled = cancelled.length;
  const subs = await rows<Sub>(sql`select ${SUB_COLS} from partner_subscriptions where status = 'active' and confirmed_at is not null and first_month <= ${monthOf(today)}::date order by id`);
  for (const sub of subs) {
    for (const month of [addMonths(monthOf(today), -1), monthOf(today)]) {
      const got = await db().transaction(async (tx) => {
        const [s] = await q<Sub>(tx, sql`select ${SUB_COLS} from partner_subscriptions where id = ${sub.id} for update`);
        return s && s.status === "active" ? issueOne(tx, s, month, today) : null;
      });
      if (got === "no_buyer") r.noBuyer++;
      else if (got === NO_CONTRACT) { r.noContract++; noContract.add(sub.partner_id); }
      else if (got) r.issued++;
    }
  }
  // ❗ админу: у этих партнёров подписка есть, а договора нет — счёт не выписан (раз в сутки, без повтора каждые 10 минут)
  if (noContract.size > 0 && (o.alert ?? alertWindow(now))) {
    const names = await rows<{ name: string }>(sql`select name from partners where id in (${sql.join([...noContract].map((id) => sql`${id}`), sql`, `)}) order by name`);
    const text = `❗ Подписка без договора — месячный счёт не выписан: ${names.map((x) => x.name).join(", ")}.\nВнесите номер договора: «Админ → Партнёры → Пакет» или «Договор…» в карточке партнёра — счёт выпишется при ближайшем запуске.`;
    await Promise.resolve((o.notify ?? ((t: string) => tgSend(ADMIN_TG_TOKEN(), ADMIN_TG_CHAT(), t)))(text)).catch(() => undefined);
  }
  // письма со счетами: новые и не дошедшие в течение 3 суток
  const due = await rows<{ id: string; sid: string; name: string; invoice_no: string; invoice_date: string; qty: number; sum_kop: string; advance_kop: string; purpose: string; email: string; invoice_pdf: Uint8Array | null }>(sql`
    select i.id, i.subscription_id as sid, i.invoice_pdf, p.name, i.invoice_no, to_char(i.invoice_date, 'YYYY-MM-DD') as invoice_date, i.qty, i.sum_kop::text, i.advance_kop::text, i.purpose,
      coalesce((select c.invoice_email from partner_subscription_changes c where c.subscription_id = i.subscription_id and c.invoice_email is not null and c.from_month <= i.month order by c.from_month desc, c.id desc limit 1), s.invoice_email) as email
    from partner_sub_invoices i join partners p on p.id = i.partner_id join partner_subscriptions s on s.id = i.subscription_id
    where i.mailed_at is null and i.invoice_date >= ${addDays(today, -3)}::date order by i.id`);
  for (const d of due) {
    // PDF счёта — вложением (решение владельца TG 367); нет файла или больше 5 МБ — без вложения, ссылка на кабинет
    const pdf = d.invoice_pdf ? Buffer.from(d.invoice_pdf) : null;
    const att: MailAttachment[] | undefined = pdf && pdf.length > 0 && pdf.length <= MAIL_PDF_MAX
      ? [{ filename: invoiceFileName(d.invoice_no, d.invoice_date), content: pdf, contentType: "application/pdf" }] : undefined;
    const m = invoiceMail({ id: Number(d.sid), partnerName: d.name, invoiceNo: d.invoice_no, invoiceDate: d.invoice_date, qty: d.qty, sumKop: Number(d.sum_kop), advanceKop: Number(d.advance_kop), purpose: d.purpose, attached: !!att });
    // Z130-n2 М2: письмо со счётом шлёт ТОЛЬКО тот запуск, что взял строку (`for update skip locked`) и отметит её в той же транзакции: два одновременных запуска одно письмо не дублируют
    const res = await db().transaction(async (tx) => {
      const [mine] = await q<{ id: string }>(tx, sql`select id from partner_sub_invoices where id = ${Number(d.id)} and mailed_at is null for update skip locked`);
      if (!mine) return "taken" as const;
      const ok = await send(d.email, m.subject, m.text, att).catch(() => false);
      if (ok) await tx.execute(sql`update partner_sub_invoices set mailed_at = now() where id = ${Number(d.id)}`);
      return ok ? ("sent" as const) : ("failed" as const);
    });
    if (res === "sent") r.mailed++;
    else if (res === "failed") r.mailFailed++;
  }
  return r;
}

export type SubView = {
  subscription: (Sub & { number: string; unit: number; sum: number; nextInvoice: string | null; scheduled: { fromMonth: string; qty: number | null; day: number | null; cancel: boolean }[] }) | null;
  invoices: { id: number; no: string; date: string; qty: number; sumKop: number; advanceKop: number; status: "open" | "paid"; creditedQty: number }[];
  code: string;
  advanceKop: number;
  /** Данные покупателя для счёта (если ещё не введены — форма спросит) и почта партнёра для подсказки, уведомления об остатке. */
  buyer: { name: string; inn: string; kpp: string };
  defaultEmail: string;
  lowMail: boolean;
};

/** Экран «Подписка» своего партнёра: подписка с ближайшим счётом и запланированными изменениями, счета, код партнёра, аванс. */
export async function subscriptionView(partnerId: string, now = new Date()): Promise<SubView> {
  const today = moscowToday(now);
  const [s] = await rows<Sub>(sql`select ${SUB_COLS} from partner_subscriptions where partner_id = ${partnerId} order by (status = 'active') desc, id desc limit 1`);
  const invoices = await rows<{ id: string; invoice_no: string; d: string; qty: number; sum_kop: string; advance_kop: string; status: "open" | "paid"; credited_qty: number }>(sql`
    select id, invoice_no, to_char(invoice_date, 'YYYY-MM-DD') as d, qty, sum_kop::text, advance_kop::text, status, credited_qty from partner_sub_invoices where partner_id = ${partnerId} order by id desc limit 60`);
  const [a] = await rows<{ n: string }>(sql`select coalesce(sum(amount_kop), 0)::text as n from partner_advance where partner_id = ${partnerId}`);
  const [pt] = await rows<{ legal_name: string | null; inn: string | null; kpp: string | null; email: string | null; low_mail: boolean }>(sql`select legal_name, inn, kpp, email, low_mail from partners where id = ${partnerId}`);
  const base: SubView = {
    subscription: null,
    invoices: invoices.map((x) => ({ id: Number(x.id), no: x.invoice_no, date: x.d, qty: x.qty, sumKop: Number(x.sum_kop), advanceKop: Number(x.advance_kop), status: x.status, creditedQty: x.credited_qty })),
    code: rlCode(partnerId),
    advanceKop: Math.max(0, Number(a!.n)),
    buyer: { name: pt?.legal_name ?? "", inn: pt?.inn ?? "", kpp: pt?.kpp ?? "" },
    defaultEmail: pt?.email ?? "",
    lowMail: pt?.low_mail ?? true,
  };
  if (!s) return base;
  const changes = await rows<Change>(sql`select ${CH_COLS} from partner_subscription_changes where subscription_id = ${s.id} order by from_month, id`);
  const invoiced = new Set((await rows<{ m: string }>(sql`select to_char(month, 'YYYY-MM-DD') as m from partner_sub_invoices where subscription_id = ${s.id}`)).map((r) => r.m));
  const cur = paramsFor(s, changes, monthOf(today));
  const nx = s.status === "active" && s.confirmed_at ? nextInvoice(s, changes, invoiced, today) : null;
  const p = nx ? paramsFor(s, changes, nx.month) : cur;
  const { unit, sum } = subPrice(p.qty);
  return {
    ...base,
    subscription: { ...s, qty: p.qty, day: p.day, invoice_email: p.email, number: subNumber(s.id), unit, sum, nextInvoice: nx?.date ?? null,
      scheduled: changes.filter((c) => c.from_month > monthOf(today)).map((c) => ({ fromMonth: c.from_month, qty: c.qty, day: c.day, cancel: c.cancel })) },
  };
}

/** Готовый счёт подписки (PDF) — только свой партнёр. */
export async function subInvoicePdf(partnerId: string, id: number): Promise<{ no: string; pdf: Buffer } | null> {
  if (!Number.isSafeInteger(id) || id < 1) return null;
  const [r] = await rows<{ invoice_no: string; invoice_pdf: Buffer }>(sql`select invoice_no, invoice_pdf from partner_sub_invoices where id = ${id} and partner_id = ${partnerId} and invoice_pdf is not null`);
  return r ? { no: r.invoice_no, pdf: Buffer.from(r.invoice_pdf) } : null;
}

/** Id действующей подписки партнёра (для правки и отмены из кабинета) или null. */
export async function activeSubscriptionId(partnerId: string): Promise<number | null> {
  const [r] = await rows<{ id: string }>(sql`select id from partner_subscriptions where partner_id = ${partnerId} and status = 'active' limit 1`);
  return r ? Number(r.id) : null;
}

/** «Присылать справочные уведомления об остатке» — переключатель партнёра в кабинете (Приложение № 2, п. 9: Заказчик вправе отключить). */
export async function setNotifications(partnerId: string, on: boolean): Promise<void> {
  await db().execute(sql`update partners set low_mail = ${on} where id = ${partnerId}`);
}
