// Общие куски SQL очереди пробы (план agent-trial-01, T-A). Условие «можно забрать» — ОДНО на claim и на счёт
// `queueAhead` страницы (поправка Codex: позицию не храним, считаем тем же условием и порядком; `inLine` = оно же + задание, что идёт сейчас).
// «Воркер на связи» — тоже одно (`workerOnline`), для workerAlive и queueBusy страницы.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { TRIAL_WORKER_ALIVE_SEC, partnerTourDays, trialFileHours, trialResultDays } from "@/lib/trial/config";

/** Время в ISO-8601 UTC (строки драйвера `2026-11-09 13:12:00+00` Date разбирает не везде). */
export const iso = (col: SQL): SQL => sql`to_char(${col} at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"')`;

/** Задание НЕ ждёт «Далее» на экране таблицы комнат (`komnaty_state = 'wait'`, план try-skvoznoy-02 С1): такое не берётся воркером, не «зависшее»
 *  и не в счёте очереди — ждёт сколько угодно (TG 1961). */
export const notWaiting = (t?: SQL): SQL => (t ? sql`coalesce(${t}.komnaty_state, '') <> 'wait'` : sql`coalesce(komnaty_state, '') <> 'wait'`);

/** Задание можно отдать воркеру: в очереди и пора, или аренда истекла; попытки не исчерпаны; файл на месте; не ждёт «Далее» (С1). */
export const claimable = (t: SQL): SQL => sql`(((${t}.status = 'queued' and ${t}.next_run_at <= now())
  or (${t}.status = 'running' and ${t}.lease_until < now()))
  and ${t}.attempt < ${t}.max_attempts and ${t}.input_path is not null and ${notWaiting(t)})`;

/** Задание ведёт воркер прямо сейчас: running с живой арендой (heartbeat продлевает её раз в 10 с) и не ждёт «Далее». */
export const leaseLive = (t: SQL): SQL => sql`(${t}.status = 'running' and ${t}.lease_until >= now() and ${notWaiting(t)})`;

/** Место в очереди (`queueAhead`): впереди — те, что ждут воркера (`claimable`), и те, что он ведёт сейчас (TG 2217: чужое идёт — «перед вашим 1»). */
export const inLine = (t: SQL): SQL => sql`(${claimable(t)} or ${leaseLive(t)})`;

/** Воркер `w` (строка trial_workers) держит ЖИВУЮ аренду задания или пересборки. Долгое задание при `pool_max = 1` ведётся синхронно — опроса (`claim`)
 *  в это время нет, но аренду продлевает heartbeat: по ней видно, что воркер занят, а не пропал (Z101: второй запуск того же id не занимает
 *  строку, пока аренда жива, `repo-worker.ts:touchWorkerSingle`). */
export const workerLeaseHeld = (w: SQL): SQL => sql`(exists (select 1 from trial_jobs lj where lj.worker_id = ${w}.id and ${leaseLive(sql.raw("lj"))})
  or exists (select 1 from trial_rebuilds lr where lr.worker_id = ${w}.id and lr.status = 'running' and lr.lease_until >= now()))`;

/** Воркер `w` (строка trial_workers) НА СВЯЗИ — одно условие для страницы (`workerAlive`) и «очередь занята» (`queueBusy`), TG 2217:
 *  опрашивал за TRIAL_WORKER_ALIVE_SEC ИЛИ держит живую аренду задания или пересборки. Пока воркер ведёт задание (concurrency 1), claim
 *  он не шлёт — его жизнь видна по heartbeat, а heartbeat продлевает аренду; для пересборки («Сохранить» С4, «Обустроить») — та же аренда
 *  своей таблицы. Аренда — чтением, без записи в trial_workers: heartbeat не знает workerId/версии и не затрёт paused_reason. */
export const workerOnline = (w: SQL): SQL => sql`(${w}.last_seen > now() - make_interval(secs => ${TRIAL_WORKER_ALIVE_SEC}::int) or ${workerLeaseHeld(w)})`;

/** Поля финального статуса: сроки файла и результата (оба 30 дн., `lib/trial/config.ts`) считаются от него; у задания партнёра (`partner_id`) — оба 365 дн.
 *  (`partnerTourDays`, владелец TG 4793). Пересборки срок не продлевают. Использовать только в `update trial_jobs` — `partner_id` берётся из строки. */
export const terminalSet = (env = process.env): SQL => sql`finished_at = now(), lease_until = null,
  expires_at = now() + case when partner_id is not null then make_interval(days => ${partnerTourDays(env)}::int) else make_interval(hours => ${trialFileHours(env)}::int) end,
  result_expires_at = now() + make_interval(days => case when partner_id is not null then ${partnerTourDays(env)}::int else ${trialResultDays(env)}::int end)`;

/** Строки запроса как массив (postgres-js отдаёт массив-результат). */
export async function rows<T>(q: SQL): Promise<T[]> {
  return (await db().execute(q)) as unknown as T[];
}

/** jsonb из драйвера: объект или (на всякий случай) строка. */
export const jsonOf = <T>(v: unknown): T => (typeof v === "string" ? (JSON.parse(v) as T) : (v as T));
