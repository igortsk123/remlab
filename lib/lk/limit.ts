// Данные экрана «Лимит» и заявка на пополнение (кабинет партнёра, шаг 2). Партнёр видит только своё: каждый запрос — по id из сессии.
// Остаток — сумма журнала `partner_limit_ledger`; заявка ничего не меняет в журнале — пакет ставит администратор («Партнёры → Пакет»).

import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { ADMIN_TG_CHAT, ADMIN_TG_TOKEN, tgSend } from "@/lib/leads/tg";
import { lowAtOf, monthName, plan, quote, stateOf, MAX_SIZE, type LimitData } from "@/lib/lk/limit-view";
import { num } from "@/lib/admin/partners-view";
import { checkBuyer, type Buyer, type BuyerError } from "@/lib/lk/buyer";

type Raw = {
  name: string; low_mail: boolean; remaining: number; total: number; last_topup: number | null; issued_at: string | null; mail_sent: boolean;
  paid_ever: boolean; month_bought: number; resets_on: string; legal_name: string | null; inn: string | null; kpp: string | null;
};

/** Начало месяца по Москве — от него считается «куплено с 1-го числа» (правка 5 владельца). */
const MONTH_START = sql`(date_trunc('month', now() at time zone 'Europe/Moscow') at time zone 'Europe/Moscow')`;
const BOUGHT = (partnerId: string) => sql`coalesce((select sum(qty) from partner_limit_ledger b where b.partner_id = ${partnerId} and b.kind = 'paid' and b.created_at >= ${MONTH_START}), 0)::int`;

export async function lkLimit(partnerId: string): Promise<LimitData | null> {
  const [p] = await rows<Raw>(sql`
    select p.name, p.low_mail, p.legal_name, p.inn, p.kpp,
      ${BOUGHT(partnerId)} as month_bought,
      to_char(date_trunc('month', now() at time zone 'Europe/Moscow') + interval '1 month', 'YYYY-MM-DD') as resets_on,
      exists (select 1 from partner_limit_ledger x where x.partner_id = p.id and x.kind = 'paid') as paid_ever,
      coalesce((select sum(qty) from partner_limit_ledger l where l.partner_id = p.id), 0)::int as remaining,
      coalesce((select sum(qty) from partner_limit_ledger l where l.partner_id = p.id and kind in ('test', 'paid')), 0)::int as total,
      (select t.qty from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid') order by t.id desc limit 1) as last_topup,
      (select to_char(t.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid') order by t.id desc limit 1) as issued_at,
      exists (select 1 from partner_webhook_outbox o where o.partner_id = p.id and o.type in ('limit.low', 'limit.exhausted') and o.mail_status = 'sent'
        and o.created_at >= coalesce((select max(t.created_at) from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid')), '-infinity')) as mail_sent
    from partners p where p.id = ${partnerId}`);
  if (!p) return null;
  const days = await rows<{ day: string; n: number }>(sql`
    select to_char(d, 'YYYY-MM-DD') as day, coalesce(c.n, 0)::int as n
    from generate_series((now() at time zone 'Europe/London')::date - 13, (now() at time zone 'Europe/London')::date, interval '1 day') d
    left join (select (created_at at time zone 'Europe/London')::date as day, count(*)::int as n from partner_limit_ledger
      where partner_id = ${partnerId} and kind = 'reserve' and created_at > now() - interval '15 days' group by 1) c on c.day = d::date
    order by d`);
  const [rq] = await rows<{ id: string; qty: number; unit_rub: number; sum_rub: number; at: string; invoice_no: string | null }>(sql`
    select id, qty, unit_rub, sum_rub, invoice_no, to_char(created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at
    from partner_topup_requests where partner_id = ${partnerId} and status = 'open'`);
  const last = p.last_topup ?? 0;
  return {
    name: p.name,
    size: p.total,
    remaining: p.remaining,
    pack: p.paid_ever ? "paid" : "test",   // платный — как только была хоть одна оплата (раньше считали по размеру: 100 и больше)
    state: stateOf(p.remaining, last),
    lastTopup: last,
    issuedAt: p.issued_at,
    lowAt: lowAtOf(last),
    lowMail: p.low_mail,
    mailSent: p.mail_sent,
    days,
    request: rq ? { id: Number(rq.id), qty: rq.qty, unit: rq.unit_rub, sum: rq.sum_rub, at: rq.at, nomer: rq.invoice_no } : null,
    monthBought: p.month_bought,
    monthResetsOn: p.resets_on,
    buyer: { name: p.legal_name ?? "", inn: p.inn ?? "", kpp: p.kpp ?? "" },
  };
}

export type RequestResult =
  | { ok: true; id: number; nomer: string; qty: number; sum: number; unit: number }
  | { ok: false; error: "bad_qty" | "not_found" | BuyerError };

/** Число планировок в заявке: целое, от 1 до предела. */
export const isQty = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 1 && v <= MAX_SIZE;

const CONDITIONS = ["В назначении платежа укажите номер счёта.", "Планировки зачисляются после поступления оплаты."];

/**
 * «Пополнить» = сразу счёт на оплату (правки 5 и 6 владельца). Цена одна на всю покупку — по ступени суммы «куплено с 1-го числа (Москва) + эта покупка»;
 * считает сервер, штуки — единственное, что берётся с экрана. Счёт (PDF) собирается тут же и хранится готовым вместе с заявкой.
 * Заявка одна открытая: новый счёт снимает прежний неоплаченный (он остаётся в базе со статусом «cancelled»). Данные покупателя запоминаются.
 */
export async function requestTopup(partnerId: string, staffId: number, qtyRaw: unknown, buyerRaw?: { name?: unknown; inn?: unknown; kpp?: unknown }): Promise<RequestResult> {
  if (!isQty(qtyRaw)) return { ok: false, error: "bad_qty" };
  const qty = qtyRaw;
  const b = checkBuyer(buyerRaw);
  if (!b.ok) return { ok: false, error: b.error };
  const buyer: Buyer = b.buyer;
  // Модуль счёта (pdf-lib, шрифты) тяжёлый: подключаем только когда счёт и правда выставляется
  const { nastrojkiScheta, nomerScheta, schetPartneru } = await import("@/lib/partner/schet");
  const done = await db().transaction(async (tx) => {
    const own = (await tx.execute(sql`select name from partners where id = ${partnerId} for update`)) as unknown as { name: string }[];
    if (!own[0]) return null;
    const [bought] = (await tx.execute(sql`select ${BOUGHT(partnerId)} as n, to_char(now() at time zone 'Europe/Moscow', 'YYYY-MM-DD') as day`)) as unknown as { n: number; day: string }[];
    const { unit, sum } = quote(qty, bought!.n);
    const [seq] = (await tx.execute(sql`select nextval('partner_invoice_seq')::int as n`)) as unknown as { n: number }[];
    const poryadkovyj = nastrojkiScheta().nomer.nachalo - 1 + seq!.n;
    const day = bought!.day;
    const [y, m] = day.split("-");
    const monthWord = monthName(new Date(`${y}-${m}-15T12:00:00Z`));
    const pdf = await schetPartneru({
      poryadkovyj,
      data: day,
      pokupatel: { nazvanie: buyer.name, inn: buyer.inn, ...(buyer.kpp ? { kpp: buyer.kpp } : {}) },
      pozicii: [{ nazvanie: `Генерация 3D-тура по планировке (тариф на ${monthWord} ${y} г.)`, kolvo: qty, ed: "шт", cena: unit }],
      usloviya: CONDITIONS,
    });
    const nomer = nomerScheta(poryadkovyj, day);
    await tx.execute(sql`update partner_topup_requests set status = 'cancelled', closed_at = now() where partner_id = ${partnerId} and status = 'open'`);
    const [row] = (await tx.execute(sql`insert into partner_topup_requests (partner_id, staff_id, qty, unit_rub, sum_rub, invoice_no, invoice_date, buyer, invoice_pdf)
      values (${partnerId}, ${staffId}, ${qty}, ${unit}, ${sum}, ${nomer}, ${day}::date, ${JSON.stringify(buyer)}::jsonb, ${pdf}) returning id`)) as unknown as { id: string }[];
    await tx.execute(sql`update partners set legal_name = ${buyer.name}, inn = ${buyer.inn}, kpp = ${buyer.kpp || null} where id = ${partnerId}`);
    return { id: Number(row!.id), name: own[0].name, nomer, unit, sum };
  });
  if (done === null) return { ok: false, error: "not_found" };
  // Администратору — в служебный бот с расчётом; без токена молча (заявка всё равно в базе и видна в журнале). Не ждём ответа Telegram.
  void tgSend(ADMIN_TG_TOKEN(), ADMIN_TG_CHAT(), `Счёт № ${done.nomer} на пополнение: ${done.name}\n${plan(qty)} × ${done.unit} ₽ = ${num(done.sum)} ₽\nКогда оплата придёт — «Админ → Партнёры → Пакет».`);
  return { ok: true, id: done.id, nomer: done.nomer, qty, sum: done.sum, unit: done.unit };
}

/** Готовый счёт партнёра (PDF) — только свой, по номеру заявки; чужой или несуществующий — null. */
export async function invoiceOf(partnerId: string, requestId: number): Promise<{ nomer: string; pdf: Buffer } | null> {
  if (!Number.isSafeInteger(requestId) || requestId < 1) return null;
  const [r] = await rows<{ invoice_no: string; invoice_pdf: Buffer }>(sql`select invoice_no, invoice_pdf from partner_topup_requests
    where id = ${requestId} and partner_id = ${partnerId} and invoice_pdf is not null`);
  return r ? { nomer: r.invoice_no, pdf: Buffer.from(r.invoice_pdf) } : null;
}

/** Админ пополнил пакет — открытая заявка закрывается (вызывается из транзакции `setPackage`). */
export const closeRequestSql = (partnerId: string) => sql`update partner_topup_requests set status = 'done', closed_at = now() where partner_id = ${partnerId} and status = 'open'`;
