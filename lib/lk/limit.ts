// Данные экрана «Лимит» и заявка на пополнение (кабинет партнёра, шаг 2). Партнёр видит только своё: каждый запрос — по id из сессии.
// Остаток — сумма журнала `partner_limit_ledger`; заявка ничего не меняет в журнале — пакет ставит администратор («Партнёры → Пакет»).

import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { ADMIN_TG_CHAT, ADMIN_TG_TOKEN, tgSend } from "@/lib/leads/tg";
import { lowAtOf, plan, quote, stateOf, uslugaName, MAX_SIZE, type LimitData } from "@/lib/lk/limit-view";
import { burnExpiredFor, nearestExpiry, packsOf } from "@/lib/partner-api/srok";
import { num } from "@/lib/admin/partners-view";
import { checkBuyer, type Buyer, type BuyerError } from "@/lib/lk/buyer";
import { TOPUP_KINDS } from "@/lib/partner-api/limit";
import USLOVIYA from "@/lib/lk/usloviya.json";
import { NO_CONTRACT, dogovorOf, osnovanieDogovora } from "@/lib/partner/dogovor";

type Raw = {
  name: string; low_mail: boolean; remaining: number; total: number; last_topup: number | null; issued_at: string | null; mail_sent: boolean;
  paid_ever: boolean; legal_name: string | null; inn: string | null; kpp: string | null; contract_no: string | null; contract_date: string | null;
};

export async function lkLimit(partnerId: string): Promise<LimitData | null> {
  await burnExpiredFor(partnerId);   // срок вышел — сгорело новой строкой журнала, остаток ниже уже без него (срок пакета 12 мес)
  const [p] = await rows<Raw>(sql`
    select p.name, p.low_mail, p.legal_name, p.inn, p.kpp, p.contract_no, to_char(p.contract_date, 'YYYY-MM-DD') as contract_date,
      exists (select 1 from partner_limit_ledger x where x.partner_id = p.id and x.kind = 'paid') as paid_ever,
      coalesce((select sum(qty) from partner_limit_ledger l where l.partner_id = p.id), 0)::int as remaining,
      coalesce((select sum(qty) from partner_limit_ledger l where l.partner_id = p.id and kind in ${TOPUP_KINDS}), 0)::int as total,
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
  const packs = await packsOf(partnerId);   // остаток каждого пакета считает база (FIFO по сроку), экран только показывает
  const burned = packs.reduce((n, x) => n + x.burned, 0);
  return {
    name: p.name,
    size: p.total - burned,   // сгоревшее не «потрачено»: размер считаем без него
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
    packages: packs,
    burned,
    nearest: nearestExpiry(packs),
    buyer: { name: p.legal_name ?? "", inn: p.inn ?? "", kpp: p.kpp ?? "" },
    needContract: dogovorOf(p.contract_no, p.contract_date) === null,   // то же условие, что отказ `requestTopup` (no_contract): экран показывает заранее
  };
}

/** Тот же счёт (те же штуки и покупатель) за столько секунд — повтор двойного клика или двух вкладок: возвращаем уже выставленный, нового номера нет. */
export const TOPUP_REPLAY_SEC = 20;

export type RequestResult =
  | { ok: true; id: number; nomer: string; qty: number; sum: number; unit: number; /** повтор: новый счёт не выставлен */ replayed?: true }
  | { ok: false; error: "bad_qty" | "not_found" | typeof NO_CONTRACT | BuyerError };

/** Число планировок в заявке: целое, от 1 до предела. */
export const isQty = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 1 && v <= MAX_SIZE;

/** Условия счёта (п. 4.4 договора-лицензии): срок оплаты — `usloviya.json` (10 рабочих дней), предоплата 100 %. */
export const CONDITIONS = [`Оплатить в течение ${USLOVIYA.oplataRabDnej} рабочих дней с даты счёта.`, "В назначении платежа укажите номер счёта.", "Планировки зачисляются после поступления оплаты."];

/** «Основание» счёта — в `lib/partner/dogovor.ts` (там же правило «без договора»); имя здесь прежнее. */
export { osnovanieDogovora };

/**
 * «Пополнить» = сразу счёт на оплату (правки 5 и 6 владельца). Цена одна на всю покупку — по ступени ОБЪЁМА этого пакета (п. 2.1–2.2 договора);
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
    const own = (await tx.execute(sql`select name, contract_no, to_char(contract_date, 'YYYY-MM-DD') as contract_date from partners where id = ${partnerId} for update`)) as unknown as { name: string; contract_no: string | null; contract_date: string | null }[];
    if (!own[0]) return null;
    // Счёт — только по договору (Z179): номера нет — счёт не выписываем и номер из очереди не берём; номер вносит админ («Партнёры → Пакет») или разбор договора
    const dogovor = dogovorOf(own[0].contract_no, own[0].contract_date);
    if (!dogovor) return NO_CONTRACT;
    const [today] = (await tx.execute(sql`select to_char(now() at time zone 'Europe/Moscow', 'YYYY-MM-DD') as day`)) as unknown as { day: string }[];
    const { unit, sum } = quote(qty);
    // Повтор: партнёр уже под блокировкой строки; открытый счёт на те же штуки и того же покупателя, выставленный только что, — он и есть ответ
    const [dup] = (await tx.execute(sql`select id, invoice_no from partner_topup_requests where partner_id = ${partnerId} and status = 'open' and qty = ${qty}
      and buyer = ${JSON.stringify(buyer)}::jsonb and created_at > now() - make_interval(secs => ${TOPUP_REPLAY_SEC}) order by id desc limit 1`)) as unknown as { id: string; invoice_no: string }[];
    if (dup) return { id: Number(dup.id), name: own[0].name, nomer: dup.invoice_no, unit, sum, replayed: true as const };
    const [seq] = (await tx.execute(sql`select nextval('partner_invoice_seq')::int as n`)) as unknown as { n: number }[];
    const poryadkovyj = nastrojkiScheta().nomer.nachalo - 1 + seq!.n;
    const day = today!.day;
    const osnovanie = dogovor.osnovanie;
    const pdf = await schetPartneru({
      poryadkovyj,
      data: day,
      pokupatel: { nazvanie: buyer.name, inn: buyer.inn, ...(buyer.kpp ? { kpp: buyer.kpp } : {}) },
      pozicii: [{ nazvanie: uslugaName(qty), kolvo: qty, ed: "шт", cena: unit }],
      osnovanie,
      usloviya: CONDITIONS,
    });
    const nomer = nomerScheta(poryadkovyj, day);
    await tx.execute(sql`update partner_topup_requests set status = 'cancelled', closed_at = now() where partner_id = ${partnerId} and status = 'open'`);
    const [row] = (await tx.execute(sql`insert into partner_topup_requests (partner_id, staff_id, qty, unit_rub, sum_rub, invoice_no, invoice_date, buyer, invoice_pdf)
      values (${partnerId}, ${staffId}, ${qty}, ${unit}, ${sum}, ${nomer}, ${day}::date, ${JSON.stringify(buyer)}::jsonb, ${pdf}) returning id`)) as unknown as { id: string }[];
    await tx.execute(sql`update partners set legal_name = ${buyer.name}, inn = ${buyer.inn}, kpp = ${buyer.kpp || null} where id = ${partnerId}`);
    return { id: Number(row!.id), name: own[0].name, nomer, unit, sum, replayed: undefined };
  });
  if (done === null) return { ok: false, error: "not_found" };
  if (done === NO_CONTRACT) return { ok: false, error: NO_CONTRACT };
  // Администратору — в служебный бот с расчётом; без токена молча (заявка всё равно в базе и видна в журнале). Не ждём ответа Telegram.
  if (done.replayed) return { ok: true, id: done.id, nomer: done.nomer, qty, sum: done.sum, unit: done.unit, replayed: true };   // повтор — администратору второй раз не пишем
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
