// Данные экрана «Лимит» и заявка на пополнение (кабинет партнёра, шаг 2). Партнёр видит только своё: каждый запрос — по id из сессии.
// Остаток — сумма журнала `partner_limit_ledger`; заявка ничего не меняет в журнале — пакет ставит администратор («Партнёры → Пакет»).

import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { ADMIN_TG_CHAT, ADMIN_TG_TOKEN, tgSend } from "@/lib/leads/tg";
import { lowAtOf, plan, quote, stateOf, MAX_SIZE, type LimitData } from "@/lib/lk/limit-view";
import { packKind, num } from "@/lib/admin/partners-view";

type Raw = {
  name: string; low_mail: boolean; remaining: number; total: number; last_topup: number | null; issued_at: string | null; mail_sent: boolean;
};

export async function lkLimit(partnerId: string): Promise<LimitData | null> {
  const [p] = await rows<Raw>(sql`
    select p.name, p.low_mail,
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
  const [rq] = await rows<{ qty: number; sum_rub: number; at: string }>(sql`
    select qty, sum_rub, to_char(created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at
    from partner_topup_requests where partner_id = ${partnerId} and status = 'open'`);
  const last = p.last_topup ?? 0;
  return {
    name: p.name,
    size: p.total,
    remaining: p.remaining,
    pack: packKind(p.total),
    state: stateOf(p.remaining, last),
    lastTopup: last,
    issuedAt: p.issued_at,
    lowAt: lowAtOf(last),
    lowMail: p.low_mail,
    mailSent: p.mail_sent,
    days,
    request: rq ? { qty: rq.qty, sum: rq.sum_rub, at: rq.at } : null,
  };
}

export type RequestResult = { ok: true; qty: number; sum: number; unit: number } | { ok: false; error: "bad_qty" | "not_found" };

/** Заявка на пополнение: одна открытая на партнёра — новая заменяет прежнюю. Расчёт делает сервер (штуки × цена ступени КП), число с экрана ему не нужно. */
export const isQty = (v: unknown): v is number => typeof v === "number" && Number.isInteger(v) && v >= 1 && v <= MAX_SIZE;

export async function requestTopup(partnerId: string, staffId: number, qtyRaw: unknown): Promise<RequestResult> {
  if (!isQty(qtyRaw)) return { ok: false, error: "bad_qty" };
  const qty = qtyRaw;
  const { unit, sum } = quote(qty);
  const done = await db().transaction(async (tx) => {
    const own = (await tx.execute(sql`select name from partners where id = ${partnerId} for update`)) as unknown as { name: string }[];
    if (!own[0]) return null;
    await tx.execute(sql`insert into partner_topup_requests (partner_id, staff_id, qty, unit_rub, sum_rub) values (${partnerId}, ${staffId}, ${qty}, ${unit}, ${sum})
      on conflict (partner_id) where status = 'open' do update set staff_id = excluded.staff_id, qty = excluded.qty, unit_rub = excluded.unit_rub, sum_rub = excluded.sum_rub, created_at = now()`);
    return own[0].name;
  });
  if (done === null) return { ok: false, error: "not_found" };
  // Администратору — в служебный бот с расчётом; без токена молча (заявка всё равно в базе и видна в журнале). Не ждём ответа Telegram.
  void tgSend(ADMIN_TG_TOKEN(), ADMIN_TG_CHAT(), `Заявка на пополнение пакета: ${done}\n${plan(qty)} × ${unit} ₽ = ${num(sum)} ₽\nПакет ставится в «Админ → Партнёры → Пакет».`);
  return { ok: true, qty, sum, unit };
}

/** Админ пополнил пакет — открытая заявка закрывается (вызывается из транзакции `setPackage`). */
export const closeRequestSql = (partnerId: string) => sql`update partner_topup_requests set status = 'done', closed_at = now() where partner_id = ${partnerId} and status = 'open'`;
