// Список партнёров для «Админ → Партнёры» (кадр 8): остаток — сумма журнала `partner_limit_ledger`, размер — всё пополненное (тест и оплаченное).
// Почта и адреса партнёра в ответ не идут — на экране они не нужны (нет ПДн в ответах).

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { formatPhone } from "@/lib/lk/phone";
import { TOPUP_KINDS } from "@/lib/partner-api/limit";
import { leftLabel, mailLabel, statusOf, type PartnerStatus } from "@/lib/admin/partners-view";

export type PartnerItem = {
  id: string;
  name: string;
  mode: "test" | "live";
  stopped: boolean;
  size: number;
  /** Сколько всего начислено партнёру: пакеты (тест, оплата, компенсация) и ручные начисления «+»; знаменатель в «осталось N из M» — остаток не бывает больше (Z177-n54ж, находка d1: «73 из 70»). */
  credited: number;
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
  /** Счета партнёра, которые ещё не зачтены в пакет (открытый и отменённые — партнёр мог оплатить и отменённый): окно «Пакет» даёт выбрать, какой зачесть. Новые сверху, не больше 6. */
  invoices: InvoiceItem[];
  /** «Договор № … от …» партнёра: идёт в счёт строкой «Основание»; пусто — строки нет. */
  contractNo: string;
  contractDate: string;
};

export type InvoiceItem = { id: number; nomer: string; qty: number; unit: number; sum: number; status: "open" | "cancelled"; at: string };

type Raw = {
  id: string; name: string; mode: "test" | "live"; stopped: boolean; low_mail: boolean;
  remaining: number; total: number; credited: number; last_topup: number | null; used14: number; mail_sent_at: string | null;
  rq_qty: number | null; rq_sum: number | null; rq_at: string | null; rq_no: string | null;
  phone: string | null; has_code: boolean; tg_bound: boolean; contract_no: string | null; contract_date: string | null;
};

export async function listPartners(): Promise<PartnerItem[]> {
  const r = await rows<Raw>(sql`
    select p.id, p.name, p.mode, p.stopped, p.low_mail, p.phone, p.contract_no, to_char(p.contract_date, 'YYYY-MM-DD') as contract_date,
      exists (select 1 from partner_staff s where s.partner_id = p.id and s.code_hash is not null and s.active) as has_code,
      (p.phone is not null and exists (select 1 from lk_tg_contacts c where c.phone = p.phone)) as tg_bound,
      coalesce(sum(l.qty), 0)::int as remaining,
      coalesce(sum(l.qty) filter (where l.kind in ${TOPUP_KINDS}), 0)::int as total,
      coalesce(sum(l.qty) filter (where l.kind in ${TOPUP_KINDS} or (l.kind = 'adjust' and l.qty > 0)), 0)::int as credited,
      (select t.qty from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid') order by t.id desc limit 1) as last_topup,
      coalesce(-sum(l.qty) filter (where l.kind in ('reserve', 'refund', 'extend') and l.created_at > now() - interval '14 days'), 0)::int as used14,
      (select to_char(max(o.created_at) at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') from partner_webhook_outbox o
        where o.partner_id = p.id and o.type in ('limit.low', 'limit.exhausted') and o.mail_status = 'sent'
          and o.created_at >= coalesce((select max(t.created_at) from partner_limit_ledger t where t.partner_id = p.id and t.kind in ('test', 'paid')), '-infinity')) as mail_sent_at
      ,(select r.qty from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_qty,
      (select r.sum_rub from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_sum,
      (select r.invoice_no from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_no,
      (select to_char(r.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') from partner_topup_requests r where r.partner_id = p.id and r.status = 'open') as rq_at
    from partners p left join partner_limit_ledger l on l.partner_id = p.id
    group by p.id order by lower(p.name), p.id`);
  const inv = await rows<{ id: string; partner_id: string; invoice_no: string; qty: number; unit_rub: number; sum_rub: number; status: "open" | "cancelled"; at: string }>(sql`
    select id, partner_id, invoice_no, qty, unit_rub, sum_rub, status, to_char(created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at
    from partner_topup_requests where invoice_no is not null and topup_ledger_id is null and status in ('open', 'cancelled') order by id desc`);
  const byPartner = new Map<string, InvoiceItem[]>();
  for (const i of inv) {
    const list = byPartner.get(i.partner_id) ?? [];
    if (list.length < 6) list.push({ id: Number(i.id), nomer: i.invoice_no, qty: i.qty, unit: i.unit_rub, sum: i.sum_rub, status: i.status, at: i.at });
    byPartner.set(i.partner_id, list);
  }
  return r.map((x) => ({
    id: x.id,
    name: x.name,
    mode: x.mode,
    stopped: x.stopped,
    size: x.total,
    credited: x.credited,
    remaining: x.remaining,
    status: statusOf(x.stopped, x.remaining, x.last_topup ?? 0),
    left: leftLabel(x.remaining, x.used14),
    mail: mailLabel(x.low_mail, x.mail_sent_at),
    lowMail: x.low_mail,
    phone: x.phone ? formatPhone(x.phone) : null,
    hasCode: x.has_code,
    tgBound: x.tg_bound,
    request: x.rq_qty === null ? null : { qty: x.rq_qty, sum: x.rq_sum ?? 0, at: x.rq_at ?? "", nomer: x.rq_no },
    invoices: byPartner.get(x.id) ?? [],
    contractNo: x.contract_no ?? "",
    contractDate: x.contract_date ?? "",
  }));
}
