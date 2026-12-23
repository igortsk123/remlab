// Две очереди одной таблицы `trial_jobs` (план partner-api-01 § «Старый /try не трогаем», ❓331 — да, TG 4944/4963): задания партнёров ведёт
// отдельный запуск того же воркера `tools/floorplan/worker.py` (`TRIAL_WORKER_LANE=partner`, имя `papi-…`), задания людей — прежний воркер /try.
// Только при включённом API (`switch.ts`); выключен — фильтров нет, SQL как на origin/main, воркер партнёров заданий не получает.
import { type SQL, sql } from "drizzle-orm";
import { partnerApiOn } from "@/lib/partner-api/switch";

export type Lane = "try" | "partner";

/** Имя воркера партнёров начинается так: по нему /try не считает его «живым воркером» для людей (`tryWorkersOnly`). */
export const PARTNER_WORKER_PREFIX = "papi-";

export const isPartnerWorkerId = (workerId: string): boolean => workerId.startsWith(PARTNER_WORKER_PREFIX);

/** Добавка к условию выбора задания: включён — у воркера /try только люди, у воркера партнёров только партнёры; выключен — пусто. */
export const laneFilter = (t: SQL, lane: Lane): SQL => {
  if (!partnerApiOn()) return sql``;
  return lane === "partner" ? sql` and ${t}.partner_id is not null` : sql` and ${t}.partner_id is null`;
};

/** Добавка к условию «живой воркер» на страницах /try: включён — воркеры партнёров не в счёт; выключен — пусто. */
export const tryWorkersOnly = (w: SQL): SQL => (partnerApiOn() ? sql` and ${w}.id not like ${PARTNER_WORKER_PREFIX + "%"}` : sql``);
