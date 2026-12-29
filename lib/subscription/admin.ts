// «Админ → Подписки»: обзор для владельца — у кого какая подписка, какие счета ждут оплату, платежи «разобрать» и «ждём доплату», аванс.
// Действия (оформить по письму, изменить, выписка банка, ручное зачисление, возврат аванса) — функции из repo.ts / repo-pay.ts; здесь только чтение.

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { listPayments, type PaymentRow } from "@/lib/subscription/repo-pay";
import { subNumber } from "@/lib/subscription/mail";
import { rlCode } from "@/lib/subscription/naznachenie";
import { dogovorOf } from "@/lib/partner/dogovor";
import { invoiceDate, moscowToday, ruDateLong } from "@/lib/subscription/calendar";
import { nextInvoice, paramsFor, type Change } from "@/lib/subscription/repo";

export type AdminSub = {
  partnerId: string; partnerName: string; code: string; subscriptionId: number | null; number: string | null; status: "active" | "cancelled" | null;
  confirmed: boolean; qty: number | null; day: number | null; email: string | null; edo: string | null; contract: string | null; /** Договора нет — месячный счёт не выписывается, пока номер не внесён (Z179). */ noContract: boolean; advanceKop: number;
  /** Письмо со счётом ушло (`mailed_at`); false — «Письмо не отправлено» в карточке (таймер повторяет сам). */
  openInvoices: { no: string; date: string; sumKop: number; paidKop: number; mailed: boolean }[];
  /** Ближайший невыставленный счёт (та же `nextInvoice`, что в кабинете) и пояснение, если число сдвинуто календарём; у отменённой/неподтверждённой — null. */
  nextInvoice: string | null; nextNote: string | null;
};
export type AdminOverview = { subs: AdminSub[]; payments: PaymentRow[]; partners: { id: string; name: string }[] };

type R = { id: string; name: string; contract_no: string | null; cd: string | null; sid: string | null; qty: number | null; day: number | null; status: "active" | "cancelled" | null; confirmed_at: string | null;
  email: string | null; edo_operator: string | null; edo_id: string | null; adv: string; first_month: string | null };
type I = { partner_id: string; invoice_no: string; d: string; sum_kop: string; paid_kop: string; mailed: boolean };

/** Все партнёры с подпиской (действующей или отменённой) и все партнёры «живого» режима — для выбора в форме «оформить по письму». */
export async function adminOverview(now = new Date()): Promise<AdminOverview> {
  const today = moscowToday(now);
  const rs = await rows<R>(sql`
    select p.id, p.name, p.contract_no, to_char(p.contract_date, 'YYYY-MM-DD') as cd,
           s.id::text as sid, s.qty, s.day, s.status, s.confirmed_at::text as confirmed_at, s.invoice_email as email, s.edo_operator, s.edo_id, to_char(s.first_month, 'YYYY-MM-DD') as first_month,
           coalesce((select sum(amount_kop) from partner_advance a where a.partner_id = p.id), 0)::text as adv
    from partners p
    left join lateral (select * from partner_subscriptions x where x.partner_id = p.id order by (x.status = 'active') desc, x.id desc limit 1) s on true
    where not p.stopped order by (s.id is null), p.name limit 1000`);
  const inv = await rows<I>(sql`
    select partner_id, invoice_no, to_char(invoice_date, 'YYYY-MM-DD') as d, sum_kop::text, paid_kop::text, (mailed_at is not null) as mailed from partner_sub_invoices where status = 'open' order by id`);
  const live = sql`select id from partner_subscriptions where status = 'active' and confirmed_at is not null`;
  const changes = new Map<string, Change[]>();
  for (const c of await rows<Change & { sid: string }>(sql`select subscription_id::text as sid, id, to_char(from_month, 'YYYY-MM-DD') as from_month, qty, day, invoice_email, cancel
      from partner_subscription_changes where subscription_id in (${live}) order by from_month, id`)) changes.set(c.sid, [...(changes.get(c.sid) ?? []), c]);
  const invoiced = new Map<string, Set<string>>();
  for (const x of await rows<{ sid: string; m: string }>(sql`select subscription_id::text as sid, to_char(month, 'YYYY-MM-DD') as m from partner_sub_invoices where subscription_id in (${live})`))
    invoiced.set(x.sid, (invoiced.get(x.sid) ?? new Set()).add(x.m));
  /** Ближайший счёт и пояснение «5-е — нерабочий день…» — тот же расчёт, что у партнёра в кабинете (`subscriptionView`). */
  const next = (r: R): { nextInvoice: string | null; nextNote: string | null } => {
    if (!r.sid || r.status !== "active" || !r.confirmed_at || r.qty === null || r.day === null || !r.first_month) return { nextInvoice: null, nextNote: null };
    const sub = { qty: r.qty, day: r.day, invoice_email: r.email ?? "", first_month: r.first_month };
    const ch = changes.get(r.sid) ?? [];
    const nx = nextInvoice(sub, ch, invoiced.get(r.sid) ?? new Set(), today);
    if (!nx) return { nextInvoice: null, nextNote: null };
    const day = paramsFor(sub, ch, nx.month).day;
    const byCalendar = invoiceDate(nx.month, day);
    const moved = nx.date === byCalendar && byCalendar !== `${nx.month.slice(0, 8)}${String(day).padStart(2, "0")}`;
    return { nextInvoice: nx.date, nextNote: moved ? `${day}-е — нерабочий день, перенесли на ближайший рабочий` : null };
  };
  const byPartner = new Map<string, AdminSub["openInvoices"]>();
  for (const x of inv) byPartner.set(x.partner_id, [...(byPartner.get(x.partner_id) ?? []), { no: x.invoice_no, date: x.d, sumKop: Number(x.sum_kop), paidKop: Number(x.paid_kop), mailed: x.mailed === true }]);
  const subs: AdminSub[] = rs.filter((r) => r.sid !== null || byPartner.has(r.id) || Number(r.adv) !== 0).map((r) => ({
    partnerId: r.id, partnerName: r.name, code: rlCode(r.id), subscriptionId: r.sid ? Number(r.sid) : null, number: r.sid ? subNumber(Number(r.sid)) : null, status: r.status,
    confirmed: r.confirmed_at !== null, qty: r.qty, day: r.day, email: r.email, edo: [r.edo_operator, r.edo_id].filter(Boolean).join(", ") || null,
    contract: r.contract_no ? `№ ${r.contract_no}${r.cd ? ` от ${ruDateLong(r.cd)}` : ""}` : null, advanceKop: Math.max(0, Number(r.adv)), openInvoices: byPartner.get(r.id) ?? [],
    noContract: dogovorOf(r.contract_no, r.cd) === null,
    ...next(r),
  }));
  return { subs, payments: await listPayments(), partners: rs.map((r) => ({ id: r.id, name: r.name })) };
}
