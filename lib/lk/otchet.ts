// Отчёт партнёра «планировки за период по офисам и ключам» (Z134). Только свой партнёр (id из сессии). Источник — журнал лимита: «charge» (планировка
// готова и списана) и «extend» (продление тура) за период; офис и ключ берутся из задания (`trial_jobs.partner_office`, `partner_key_hash`).

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { buildReport, type Report, type ReportRow } from "@/lib/lk/otchet-view";

type Raw = { office: string | null; key_hash: string | null; label: string | null; hint: string | null; active: boolean | null; plans: number; extends: number };

/** Название ключа в отчёте: своё название, иначе начало ключа («rl_live_Ab12…W1BU»), иначе начало хеша. */
export const keyName = (label: string | null, hint: string | null, hash: string | null): string | null =>
  hash === null ? null : label && label.trim() ? label.trim() : hint ? hint : `ключ ${hash.slice(0, 8)}`;

/** `from`/`to` — уже проверенные дни (`validPeriod`), включительно, по Москве. */
export async function lkReport(partnerId: string, from: string, to: string): Promise<Report> {
  const raw = await rows<Raw>(sql`
    select coalesce(j.partner_office, '') as office, j.partner_key_hash as key_hash, k.label, k.hint, k.active,
      count(*) filter (where l.kind = 'charge')::int as plans, count(*) filter (where l.kind = 'extend')::int as extends
    from partner_limit_ledger l
    join trial_jobs j on j.id = l.job_id
    left join partner_keys k on k.key_hash = j.partner_key_hash and k.partner_id = l.partner_id
    where l.partner_id = ${partnerId} and l.kind in ('charge', 'extend')
      and l.created_at >= (${from}::date)::timestamp at time zone 'Europe/Moscow'
      and l.created_at < ((${to}::date) + 1)::timestamp at time zone 'Europe/Moscow'
    group by 1, 2, 3, 4, 5`);
  const list: ReportRow[] = raw.map((r) => ({
    office: r.office ?? "", key: keyName(r.label, r.hint, r.key_hash), keyActive: r.active ?? true, plans: Number(r.plans), extends: Number(r.extends),
  }));
  return buildReport(from, to, list);
}
