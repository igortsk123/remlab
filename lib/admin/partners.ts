// Список партнёров для «Админ → Партнёры» (кадр 8): остаток — сумма журнала `partner_limit_ledger`, размер — всё пополненное (тест и оплаченное).
// Почта и адреса партнёра в ответ не идут — на экране они не нужны (нет ПДн в ответах).

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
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
  /** Открытая заявка партнёра на пополнение (экран «Лимит» в его кабинете) — или null. */
  request: { qty: number; sum: number; at: string } | null;
};

type Raw = {
  id: string; name: string; mode: "test" | "live"; stopped: boolean; low_mail: boolean;
  remaining: number; total: number; last_topup: number | null; used14: number; mail_sent_at: string | null;
  rq_qty: number | null; rq_sum: number | null; rq_at: string | null;
};

export async function listPartners(): Promise<PartnerItem[]> {
  const r = await rows<Raw>(sql`
    select p.id, p.name, p.mode, p.stopped, p.low_mail,
      coalesce(sum(l.qty), 0)::int as remaining,
      coalesce(sum(l.qty) filter (where l.kind in ('test', 'paid')), 0)::int as total,
      (select t.qty from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid') order by t.id desc limit 1) as last_topup,
      coalesce(-sum(l.qty) filter (where l.kind in ('reserve', 'refund') and l.created_at > now() - interval '14 days'), 0)::int as used14,
      (select to_char(max(o.created_at) at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') from partner_webhook_outbox o
        where o.partner_id = p.id and o.type in ('limit.low', 'limit.exhausted') and o.mail_status = 'sent'
          and o.created_at >= coalesce((select max(t.created_at) from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid')), '-infinity')) as mail_sent_at
      ,(select r.qty from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_qty,
      (select r.sum_rub from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_sum,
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
    request: x.rq_qty === null ? null : { qty: x.rq_qty, sum: x.rq_sum ?? 0, at: x.rq_at ?? "" },
  }));
}
