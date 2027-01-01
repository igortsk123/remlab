// События пересборки в историю задания (Z177 Д, `kontrakt-d.md` § 10, решение № 9; план Астры №1033, Z4102): имена `rebuild.started|done|failed`, поля
// `jobId, rebuildId, version, cause, affectedRooms, durationMs, code`. Запись — `usageEvent(name, fields, tx?)` из `lib/usage` (зона З): строка в `usage_events`
// с заданием в колонке `job_id` — по ней и по `rebuildId` события одной пересборки собираются в историю задания. Вызывающие места не менялись: `rebuildEvent(name, fields)`.
// Что решает модуль:
//  • начало — при взятии пересборки воркером (по попытке: повтор после сбоя — новая запись), завершение — при публикации версии, ошибка — код из словаря страницы (`REBUILD_ERR`);
//  • одно событие одной пересборки пишется один раз (ключ защиты от дублей по `rebuildId`): повтор той же публикации или повторный вызов историю не удваивает;
//  • событие без задания (`jobId` пуст) в историю не попадает — писать некуда; поле, не прошедшее проверку списка событий, отбрасывается, а сам факт (обязательные поля) остаётся;
//  • сбой записи пересборку не ломает: `usageEvent` не бросает, а `rebuildEvent` не ждёт её (ответ воркера не задерживается).

import { rebuildErr } from "@/lib/trial/rebuild-kody";
import { usageEvent } from "@/lib/usage/emit";
import { EVENTS } from "@/lib/usage/events";
import type { Exec } from "@/lib/usage/store";

export type RebuildEventName = "rebuild.started" | "rebuild.done" | "rebuild.failed";

export type RebuildEventFields = {
  jobId?: string; rebuildId?: string; version?: number; cause?: string; affectedRooms?: string[]; durationMs?: number; code?: string; kind?: string; attempt?: number;
};

/** Чем закончилась запись: отправлено в `usageEvent`; пропущено — нет задания, нет номера пересборки или обязательного поля (у `done` — версии). */
export type RebuildRecord = "sent" | "no_job" | "bad_fields";

const drop = (o: Record<string, unknown>): Record<string, unknown> => Object.fromEntries(Object.entries(o).filter(([, v]) => v !== undefined && v !== null));

/** Поля события: полный набор; не прошёл проверку списка событий — только обязательные; и они не прошли — null. Ошибка всегда со словом из словаря страницы (`rebuildErr`). */
export function rebuildDetail(name: RebuildEventName, f: RebuildEventFields): Record<string, unknown> | null {
  const full =
    name === "rebuild.started" ? { rebuildId: f.rebuildId, kind: f.kind, attempt: f.attempt }
    : name === "rebuild.done" ? { rebuildId: f.rebuildId, version: f.version, cause: f.cause, durationMs: f.durationMs, affectedRooms: f.affectedRooms }
    : { rebuildId: f.rebuildId, code: rebuildErr(f.code) };
  const must = name === "rebuild.done" ? { rebuildId: f.rebuildId, version: f.version } : name === "rebuild.failed" ? { rebuildId: f.rebuildId, code: rebuildErr(f.code) } : { rebuildId: f.rebuildId };
  for (const d of [drop(full), drop(must)]) if (EVENTS[name].safeParse(d).success) return d;
  return null;
}

/** Ключ защиты от дублей: одно начало на попытку, одно завершение и одна ошибка на пересборку. */
export const rebuildDedup = (name: RebuildEventName, f: RebuildEventFields): string =>
  name === "rebuild.started" ? `${name}|${f.rebuildId}|${f.attempt ?? 0}` : `${name}|${f.rebuildId}`;

/** То же, что `rebuildEvent`, но с ожиданием записи (для тестов и вызовов внутри транзакции: `tx` — запись в неё). */
export async function recordRebuildEvent(name: RebuildEventName, fields: RebuildEventFields, tx?: Exec): Promise<RebuildRecord> {
  try {
    console.info(JSON.stringify({ event: name, ...fields }));   // журнал службы — как было до записи в историю
  } catch {
    /* журнал не должен ронять пересборку */
  }
  if (!fields.jobId) return "no_job";
  const detail = rebuildDetail(name, fields);
  if (!detail) return "bad_fields";
  await usageEvent(name, { jobId: fields.jobId, detail, dedup: rebuildDedup(name, fields) }, tx);
  return "sent";
}

/** Запись события пересборки в историю задания; не ждёт и не бросает. */
export function rebuildEvent(name: RebuildEventName, fields: RebuildEventFields, tx?: Exec): void {
  void recordRebuildEvent(name, fields, tx).catch(() => undefined);
}
