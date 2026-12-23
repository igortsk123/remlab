// Расчёт генерации партнёра API по итогу задания /try (план partner-api-01 v4 § «Лимит — как считается»). Только SQL, без базы и сети:
// его берут смены статуса задания (`lib/trial/repo-worker.ts`, `lib/trial/retention.ts`) в той же транзакции/запросе.
// done → charge (планировка получилась); failed / expired / cancelled → refund: «не план» (решает Gemini, TG 4851 ❓306 — не списываем) и наш сбой.
// На задание — ровно один расчёт (уникальный индекс `partner_limit_ledger_settle_uq`): повтор отбрасывается. Задания людей /try не трогает.

import { sql, type SQL } from "drizzle-orm";
import { partnerApiOn } from "@/lib/partner-api/switch";

/** `ids` — список номеров (`sql.join`) или подзапрос, дающий номера заданий. */
export const settleSql = (ids: SQL): SQL => sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id)
  select j.partner_id, case when j.status = 'done' then 'charge' else 'refund' end, case when j.status = 'done' then 0 else 1 end, j.id
  from trial_jobs j
  where j.id in (${ids}) and j.partner_id is not null and j.status in ('done', 'failed', 'expired', 'cancelled')
    and exists (select 1 from partner_limit_ledger r where r.job_id = j.id and r.kind = 'reserve')
  on conflict do nothing`;

/** То же, но только при включённом API (`switch.ts`). Выключено — запроса нет: смены статуса /try как на origin/main. */
export async function settleIfOn(ex: { execute: (q: SQL) => PromiseLike<unknown> }, ids: SQL): Promise<void> {
  if (partnerApiOn()) await ex.execute(settleSql(ids));
}
