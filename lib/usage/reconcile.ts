// Сверка «кабинет = админка = API = база» (Z177, зона З; kontrakt-z.md § 5). Один набор запросов: пусто — всё сошлось, иначе строки «что не так и где».
// Источник истины для денег — журнал лимита; для заданий — `trial_jobs`; события и дневная сводка сверяются между собой. Только чтение.

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";

export type Finding = { check: string; partnerId: string | null; jobId: string | null; detail: string };
type R = { partner_id: string | null; job_id: string | null; detail: string };

const SETTLE_GRACE = "2 days";

/** Контрольные запросы. `tz` — пояс дневной сводки (как у `usageEvent`). */
export async function reconcileUsage(tz = process.env.USAGE_TZ || "Europe/London"): Promise<Finding[]> {
  const out: Finding[] = [];
  const add = (check: string, r: R[]) => { for (const x of r) out.push({ check, partnerId: x.partner_id, jobId: x.job_id, detail: x.detail }); };

  // 1. деньги: каждый резерв — на существующее задание
  add("reserve_without_job", await rows<R>(sql`select l.partner_id, l.job_id, 'резерв без задания' as detail from partner_limit_ledger l
    where l.kind = 'reserve' and not exists (select 1 from trial_jobs j where j.id = l.job_id)`));
  // 2. расчёт или возврат без резерва
  add("settle_without_reserve", await rows<R>(sql`select l.partner_id, l.job_id, 'расчёт/возврат без резерва' as detail from partner_limit_ledger l
    where l.kind in ('charge', 'refund') and not exists (select 1 from partner_limit_ledger r where r.job_id = l.job_id and r.kind = 'reserve')`));
  // 3. задание закончилось, а резерв так и висит (нет ни расчёта, ни возврата) дольше двух суток
  add("reserve_not_settled", await rows<R>(sql`select v.partner_id, v.job_id, 'задание в статусе ' || v.status || ' без расчёта и возврата' as detail from usage_jobs_v v
    where v.reserves > 0 and v.charges = 0 and v.refunds = 0 and v.status in ('done', 'failed', 'cancelled', 'expired')
      and coalesce(v.finished_at, v.created_at) < now() - ${SETTLE_GRACE}::interval`));
  // 4. задание с компанией без резерва в журнале (создано в обход лимита)
  add("job_without_reserve", await rows<R>(sql`select v.partner_id, v.job_id, 'задание компании без резерва в журнале лимита' as detail from usage_jobs_v v
    where v.partner_id is not null and v.reserves = 0 and v.created_at > now() - interval '60 days'
      and not exists (select 1 from partner_limit_ledger l where l.job_id = v.job_id)
      and v.status <> 'rejected'`));
  // 5. публикация не готового или чужого задания
  add("published_not_done", await rows<R>(sql`select e.partner_id, e.job_id, 'опубликовано, а задание в статусе ' || j.status as detail
    from usage_events e join trial_jobs j on j.id = e.job_id where e.event = 'tour.published' and j.status <> 'done'`));
  // 6. дневная сводка = число событий (кроме пульса) по каждому дню и ключу — только дни, что ещё не вычищены
  add("daily_mismatch", await rows<R>(sql`with ev as (
      select (e.at at time zone ${tz})::date as day, coalesce(e.partner_id, '') as partner_id, coalesce(e.staff_id, 0) as staff_id, coalesce(e.channel, '') as channel, e.event, e.is_test, count(*)::int as n
      from usage_events e where e.event <> 'buyer.pulse' group by 1, 2, 3, 4, 5, 6)
    select nullif(coalesce(ev.partner_id, d.partner_id), '') as partner_id, null::text as job_id,
      'день ' || coalesce(ev.day, d.day) || ' ' || coalesce(ev.event, d.event) || ': событий ' || coalesce(ev.n, 0) || ', в сводке ' || coalesce(d.n, 0) as detail
    from ev full join usage_daily d on d.day = ev.day and d.partner_id = ev.partner_id and d.staff_id = ev.staff_id and d.channel = ev.channel and d.event = ev.event and d.is_test = ev.is_test
    where coalesce(ev.n, 0) <> coalesce(d.n, 0) and coalesce(ev.day, d.day) >= (select coalesce(min((e2.at at time zone ${tz})::date), current_date) from usage_events e2)`));
  return out;
}
