// Расчёт генерации партнёра API по итогу задания /try (план partner-api-01 v4 § «Лимит — как считается»). Только SQL, без базы и сети:
// его берут смены статуса задания (`lib/trial/repo-worker.ts`, `lib/trial/retention.ts`) в той же транзакции/запросе.
// done С отметкой «мебель есть» (`furniture: true`) → charge; done без неё (мебель не вышла, мебель партнёру выключена, старый воркер) → refund (Z152-n1);
// failed / expired / cancelled → refund: «не план» (решает Gemini, TG 4851 ❓306 — не списываем) и наш сбой.
// Возврат («не план») — в тот же пакет, из которого списан резерв (пакет ставит триггер журнала `partner_limit_ledger_srok`, 084; срок пакета 12 месяцев — `srok.ts`).
// На задание — ровно один расчёт (уникальный индекс `partner_limit_ledger_settle_uq`): повтор отбрасывается. Задания людей /try не трогает.
// Тем же ходом — сообщение партнёру (вебхук, П2): `plan.ready` / `plan.failed` в очередь `partner_webhook_outbox` (outbox: «итог» не ждёт сеть
// партнёра, отправляет таймер — `lib/partner-api/webhook.ts`). Одно сообщение на задание и тип (уникальный индекс), повтор — без дубля.

import { sql, type SQL } from "drizzle-orm";
import type { db } from "@/lib/db";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { FURNITURE_MARK, NO_FURNITURE_MARK } from "@/contracts/partner-api";

/** Z152 (владелец TG 6329, ❓42): воркер партнёров сдал тур БЕЗ мебели — задание `done` (тур и `plan.ready` партнёр получает), но планировка не списывается: в журнале refund.
 *  Метка — `error_code` у done-задания (его пишет `acceptResult`); сверка в SQL, поэтому догоняющий `settleAll` решает так же, как первый расчёт. */
export const NO_FURNITURE = NO_FURNITURE_MARK;
/** Отметка «мебель в туре есть» (Z152-n2): воркер партнёров сдал `furniture: true`. Z152-n1 (Astra medium за владельца, директор 30.12 12:40: «без подтверждённой
 *  мебели не списывать»): ТОЛЬКО она разрешает списание; done без отметки — refund, как «без мебели». Нужна и ответу API, и `plan.ready`. */
export const WITH_FURNITURE = FURNITURE_MARK;
const FURNITURE_JSON = sql`case when j.error_code = ${WITH_FURNITURE} then 'true'::jsonb when j.error_code = ${NO_FURNITURE} then 'false'::jsonb else 'null'::jsonb end`;
/** Z195-Э2 (владелец TG 611): «если настоящего чтения нет — не списывать». Запись стенда и кэш того же листа — не чтение: задание готово («Готово (из записи)»), пакет возвращается.
 *  null (старый воркер, воркер /try) — как раньше. Список слов — `contracts/trial.ts:READ_SOURCES`. */
const NOT_READ = sql`(j.read_source in ('record', 'cache'))`;
const CHARGED = sql`(j.status = 'done' and j.error_code = ${WITH_FURNITURE} and not coalesce(${NOT_READ}, false))`;

/** `ids` — список номеров (`sql.join`) или подзапрос, дающий номера заданий. */
export const settleSql = (ids: SQL): SQL => sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id, note)
  select j.partner_id, case when ${CHARGED} then 'charge' else 'refund' end, case when ${CHARGED} then 0 else 1 end, j.id,
    case when j.status = 'done' and ${NOT_READ} then j.read_source else null end
  from trial_jobs j
  where j.id in (${ids}) and j.partner_id is not null and j.status in ('done', 'failed', 'expired', 'cancelled')
    and exists (select 1 from partner_limit_ledger r where r.job_id = j.id and r.kind = 'reserve')
  on conflict do nothing`;

/** Номер события (Standard Webhooks `webhook-id`): при повторе отправки — прежний, партнёр по нему отбрасывает дубль. */
export const EVENT_ID = sql`'msg_' || replace(gen_random_uuid()::text, '-', '')`;

/** Причина `plan.failed` — закрытый список, без внутренних кодов (§ «Защита»: никаких следов способа). */
const FAIL_REASON = sql`case when j.error_code in ('not_plan', 'no_plan') then 'not_plan' when j.status = 'expired' then 'expired'
  when j.status = 'cancelled' then 'cancelled' else 'error' end`;

/** Статус в теле сообщения — тот же, что отдаёт `GET /plans/{id}` (`contracts/partner-api.ts:partnerStatus`): done → ready, expired → expired,
 *  остальное → failed. Иначе партнёр видит в вебхуке и в ручке два разных слова про одно задание (найдено при написании инструкции, П4). */
const PARTNER_STATUS = sql`case when j.status = 'done' then 'ready' when j.status = 'expired' then 'expired' else 'failed' end`;

/** Сообщения итога по записанному расчёту: charge → `plan.ready`, refund → `plan.failed`; исключение — done без подтверждённой мебели (Z152): refund, но сообщение `plan.ready` (тур есть). Тело тонкое — номер и `externalRef`;
 *  подробности партнёр берёт ручкой `GET /plans/{id}` (закрытый список полей). */
export const planEventsSql = (ids: SQL): SQL => sql`insert into partner_webhook_outbox (event_id, partner_id, type, job_id, payload)
  select ${EVENT_ID}, l.partner_id, case when j.status = 'done' then 'plan.ready' else 'plan.failed' end, l.job_id,
    case when j.status = 'done' then jsonb_build_object('planId', l.job_id, 'externalRef', j.partner_ref, 'status', ${PARTNER_STATUS}, 'furniture', ${FURNITURE_JSON})
      else jsonb_build_object('planId', l.job_id, 'externalRef', j.partner_ref, 'status', ${PARTNER_STATUS}, 'reason', ${FAIL_REASON}) end
  from partner_limit_ledger l join trial_jobs j on j.id = l.job_id
  where l.job_id in (${ids}) and l.kind in ('charge', 'refund')
  on conflict do nothing`;

/** Код ошибки для журнала вместо её текста (у ошибок базы — SQLSTATE `code`, иначе имя). */
export const errTag = (e: unknown): string => {
  const o = (e && typeof e === "object" ? e : {}) as { code?: unknown; name?: unknown };
  const code = typeof o.code === "string" && /^[A-Za-z0-9_]{1,12}$/.test(o.code) ? o.code : "";
  const name = typeof o.name === "string" && /^[A-Za-z0-9_]{1,40}$/.test(o.name) ? o.name : "Error";
  return code ? `${code} ${name}` : name;
};

/** База или открытая транзакция смены статуса: у обеих есть `transaction` (у транзакции — точка сохранения). */
export type SettleEx = Pick<ReturnType<typeof db>, "execute" | "transaction">;

/** То же, но только при включённом API (`switch.ts`). Выключено — запроса нет: смены статуса /try как на origin/main.
 *  Внутри транзакции смены статуса — ТОЧКОЙ СОХРАНЕНИЯ (приёмка a1 К1): сбой расчёта откатывает только расчёт, статус записывается.
 *  Иначе стойкий сбой расчёта ронял бы каждый `claim` (он начинается с `exhaustExpired`) — заданий не получали бы оба воркера, и люди /try,
 *  а итог воркера не записывался бы никогда. Нерассчитанный резерв догоняет `settleAll` (таймер сигналов, раз в минуту). false — сбой. */
export async function settleIfOn(ex: SettleEx, ids: SQL): Promise<boolean> {
  if (!partnerApiOn()) return true;
  try {
    await ex.transaction(async (sp) => {
      await sp.execute(settleSql(ids));
      await sp.execute(planEventsSql(ids));
    });
    return true;
  } catch (e) {
    console.error(`[partner-api] расчёт генерации не записан, догонит таймер (${errTag(e)})`);   // код ошибки, не текст базы: в нём бывают куски запроса (Z130 №11)
    return false;
  }
}
