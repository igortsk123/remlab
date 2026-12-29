// Две очереди одной таблицы `trial_jobs` (план partner-api-01 § «Старый /try не трогаем», ❓331 — да, TG 4944/4963): задания партнёров ведёт
// отдельный запуск того же воркера `tools/floorplan/worker.py` (`TRIAL_WORKER_LANE=partner`, имя `papi-…`), задания людей — прежний воркер /try.
// Только при включённом API (`switch.ts`); выключен — фильтров нет, SQL как на origin/main, воркер партнёров заданий не получает.
import { type SQL, sql } from "drizzle-orm";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { TRIAL_QUEUE_API_FROM_SEC } from "@/lib/trial/config";
import { claimable } from "@/lib/trial/sql";

export type Lane = "try" | "partner";

/** Имя воркера партнёров начинается так: по нему /try не считает его «живым воркером» для людей (`tryWorkersOnly`). */
export const PARTNER_WORKER_PREFIX = "papi-";

export const isPartnerWorkerId = (workerId: string): boolean => workerId.startsWith(PARTNER_WORKER_PREFIX);

/** Добавка к условию выбора задания: включён — у воркера /try только люди, у воркера партнёров только партнёры; выключен — пусто. */
export const laneFilter = (t: SQL, lane: Lane): SQL => {
  if (!partnerApiOn()) return sql``;
  return lane === "partner" ? sql` and ${t}.partner_id is not null` : sql` and ${t}.partner_id is null`;
};

/** Задание уже начато: его брали (`started_at` ставит первый claim и больше не меняет) или аренда истекла посреди работы. Раньше стояло `attempt > 0`, но после таблицы комнат и после
 *  `waiting_capacity` попытка возвращается (`attempt - 1`) — наполовину сделанное queue-задание теряло приоритет «начатого» (Z195-Э1, Astra п. 3). */
const started = (t: SQL): SQL => sql`(${t}.started_at is not null or ${t}.status = 'running')`;
/** `queue` в очереди — низкий приоритет; с 23-го часа от приёма — уже нет: иначе при потоке людей и online оно не дождалось бы последней попытки по API (`lib/trial/vyzyvalshchik.ts`). */
const isQueue = (t: SQL): SQL => sql`(coalesce(${t}.partner_speed, 'online') = 'queue' and ${t}.created_at > now() - make_interval(secs => ${TRIAL_QUEUE_API_FROM_SEC}::int))`;

/** Правило выбора у воркера партнёров (план § «Онлайн и очередь», п. 1–3; режим — `partners.speed`, копия в `trial_jobs.partner_speed` при приёме):
 *  1) начатые и зависшие; 2) `online` по времени приёма; 3) `queue` — только когда ждущих `online` и людей нет (нагрузки нет — сразу, без ожидания).
 *  Людей ведёт свой воркер /try; здесь они лишь «нагрузка дома»: пока их задания ждут, новое `queue` не берём. Срок 24 ч у `queue` (п. 4) — ступень 3.
 *  Воркер /try и выключенный API — пусто (порядок `created_at, id`, как на origin/main). */
export const lanePick = (t: SQL, lane: Lane): SQL => {
  if (lane !== "partner" || !partnerApiOn()) return sql``;
  const h = sql.raw("h");
  return sql` and (not ${isQueue(t)} or ${started(t)} or not exists (select 1 from trial_jobs h where ${claimable(h)} and h.partner_id is null))`;
};

/** Порядок выбора: у воркера партнёров — начатые, потом `online`, потом по времени; у воркера /try — по времени (как было). */
export const laneOrder = (t: SQL, lane: Lane): SQL =>
  lane === "partner" && partnerApiOn() ? sql`${started(t)} desc, ${isQueue(t)}, ${t}.created_at, ${t}.id` : sql`created_at, id`;

/** Добавка к условию «живой воркер» на страницах /try: включён — воркеры партнёров не в счёт; выключен — пусто. */
export const tryWorkersOnly = (w: SQL): SQL => (partnerApiOn() ? sql` and ${w}.id not like ${PARTNER_WORKER_PREFIX + "%"}` : sql``);
