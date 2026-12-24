// Список партнёров для «Админ → Партнёры» (кадр 8): остаток — сумма журнала `partner_limit_ledger`, размер — всё пополненное (тест и оплаченное).
// Почта и адреса партнёра в ответ не идут — на экране они не нужны (нет ПДн в ответах).

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { formatPhone } from "@/lib/lk/phone";
import { leftLabel, mailLabel, statusOf, type PartnerStatus } from "@/lib/admin/partners-view";

export type PartnerItem = {
  id: string;
  name: string;
  mode: "test" | "live";
  stopped: boolean;
  size: number;
  remaining: number;
  status: PartnerStatus;
  left: string;
  mail: string;
  lowMail: boolean;
  /** Телефон для входа («+7 999 123-45-67») или null; постоянный код — выдан ли; бот — подключил ли человек Телеграм. */
  phone: string | null;
  hasCode: boolean;
  tgBound: boolean;
  /** Открытая заявка партнёра на пополнение (экран «Лимит» в его кабинете) — или null. */
  request: { qty: number; sum: number; at: string; nomer: string | null } | null;
};

type Raw = {
  id: string; name: string; mode: "test" | "live"; stopped: boolean; low_mail: boolean;
  remaining: number; total: number; last_topup: number | null; used14: number; mail_sent_at: string | null;
  rq_qty: number | null; rq_sum: number | null; rq_at: string | null; rq_no: string | null;
  phone: string | null; has_code: boolean; tg_bound: boolean;
};

export async function listPartners(): Promise<PartnerItem[]> {
  const r = await rows<Raw>(sql`
    select p.id, p.name, p.mode, p.stopped, p.low_mail, p.phone,
      exists (select 1 from partner_staff s where s.partner_id = p.id and s.code_hash is not null and s.active) as has_code,
      (p.phone is not null and exists (select 1 from lk_tg_contacts c where c.phone = p.phone)) as tg_bound,
      coalesce(sum(l.qty), 0)::int as remaining,
      coalesce(sum(l.qty) filter (where l.kind in ('test', 'paid')), 0)::int as total,
      (select t.qty from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid') order by t.id desc limit 1) as last_topup,
      coalesce(-sum(l.qty) filter (where l.kind in ('reserve', 'refund') and l.created_at > now() - interval '14 days'), 0)::int as used14,
      (select to_char(max(o.created_at) at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') from partner_webhook_outbox o
        where o.partner_id = p.id and o.type in ('limit.low', 'limit.exhausted') and o.mail_status = 'sent'
          and o.created_at >= coalesce((select max(t.created_at) from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid')), '-infinity')) as mail_sent_at
      ,(select r.qty from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_qty,
      (select r.sum_rub from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_sum,
      (select r.invoice_no from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_no,
      (select to_char(r.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_at
    from partners p left join partner_limit_ledger l on l.partner_id = p.id
    group by p.id order by lower(p.name), p.id`);
  return r.map((x) => ({
    id: x.id,
    name: x.name,
    mode: x.mode,
    stopped: x.stopped,
    size: x.total,
    remaining: x.remaining,
    status: statusOf(x.stopped, x.remaining, x.last_topup ?? 0),
    left: leftLabel(x.remaining, x.used14),
    mail: mailLabel(x.low_mail, x.mail_sent_at),
    lowMail: x.low_mail,
    phone: x.phone ? formatPhone(x.phone) : null,
    hasCode: x.has_code,
    tgBound: x.tg_bound,
    request: x.rq_qty === null ? null : { qty: x.rq_qty, sum: x.rq_sum ?? 0, at: x.rq_at ?? "", nomer: x.rq_no },
  }));
}
