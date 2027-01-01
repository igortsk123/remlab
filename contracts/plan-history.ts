// Единая запись истории планировки в кабинете (Z4100, план Астры №1031, «Связь с конвейером», группа 4 «Прослеживаемость»).
// Все направления отдают события с общими номерами задания и версии; кабинет читает их ОДНОЙ формой: кто (автор), откуда (канал), когда, почему и какая версия.
// Здесь только форма и чистые правила (проверка, порядок, повтор) — запись и чтение из БД делают другие задачи (№1032–1036); деньги этот файл не трогает.
// Инвариант «повтор события не меняет итог»: одно событие — один `eventId`; вторая запись с тем же `eventId` в историю не входит (`dedupeHistory`).

import { z } from "zod";

/** Каналы — те же, что в `lib/usage/events.ts` (CHANNELS); равенство списков держит тест `plan-history-contract.test.ts`. */
export const HISTORY_CHANNELS = ["lk", "try", "api", "buyer", "system"] as const;
export type HistoryChannel = (typeof HISTORY_CHANNELS)[number];

/** Кто сделал: сотрудник кабинета (с номером), ключ API, покупатель по ссылке тура, администратор, система (таймер, пересборка). */
export const historyAuthor = z.discriminatedUnion("kind", [
  z.strictObject({ kind: z.literal("staff"), staffId: z.number().int().min(1) }),
  z.strictObject({ kind: z.literal("api") }),
  z.strictObject({ kind: z.literal("buyer") }),
  z.strictObject({ kind: z.literal("admin") }),
  z.strictObject({ kind: z.literal("system") }),
]);
export type HistoryAuthor = z.infer<typeof historyAuthor>;

/** Имя события — `группа.событие` строчными латинскими (как `tour.published`, `rebuild.done`); причина — короткий код, человеческий текст — в `note`. */
const eventName = z.string().regex(/^[a-z][a-z0-9_]{0,23}\.[a-z][a-z0-9_]{0,39}$/);
const code = z.string().regex(/^[a-z0-9_]{1,40}$/);
const idStr = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);

export const NOTE_MAX = 200;
export const VERSION_MAX = 1_000_000;

export const planHistoryRecord = z.strictObject({
  /** Номер события: тот же у повтора одного и того же события. */
  eventId: idStr,
  /** Задание (планировка), к которому относится запись. */
  jobId: idStr,
  event: eventName,
  author: historyAuthor,
  channel: z.enum(HISTORY_CHANNELS),
  /** Время события, UTC: `2027-01-01T12:00:00Z`. */
  at: z.iso.datetime().refine((s) => !/\.\d{4,}/.test(s), "доли секунды — не больше трёх знаков (миллисекунды): порядок по времени должен быть точным"),
  /** Версия плана, к которой относится событие (0 — исходная). */
  version: z.number().int().min(0).max(VERSION_MAX),
  /** Причина кодом; у события, где причины нет, поля нет. */
  reason: code.optional(),
  note: z.string().max(NOTE_MAX).optional(),
});
export type PlanHistoryRecord = z.infer<typeof planHistoryRecord>;

export type ParsedHistory = { ok: true; record: PlanHistoryRecord } | { ok: false; error: string };

/** Проверка одной записи без исключений: плохая запись — отказ с первой причиной (путь поля и текст), не падение. */
export function parseHistoryRecord(raw: unknown): ParsedHistory {
  const r = planHistoryRecord.safeParse(raw);
  if (r.success) return { ok: true, record: r.data };
  const i = r.error.issues[0];
  return { ok: false, error: `${i?.path.join(".") || "record"}: ${i?.message ?? "bad"}` };
}

/** Порядок истории: по времени, затем по версии, затем по заданию и номеру события — один и тот же порядок при любом порядке прихода.
 *  Только для записей, прошедших `parseHistoryRecord` (у непроверенных время может не разобраться). */
export function compareHistory(a: PlanHistoryRecord, b: PlanHistoryRecord): number {
  const t = Date.parse(a.at) - Date.parse(b.at);
  if (t !== 0) return t;
  if (a.version !== b.version) return a.version - b.version;
  if (a.jobId !== b.jobId) return a.jobId < b.jobId ? -1 : 1;
  if (a.eventId !== b.eventId) return a.eventId < b.eventId ? -1 : 1;
  const [x, y] = [JSON.stringify(a), JSON.stringify(b)];   // повторы, различающиеся только содержимым (автор, причина, заметка), — тоже в одном порядке
  return x < y ? -1 : x > y ? 1 : 0;
}

/** Повторы убираются по паре «задание + номер события»: события разных заданий с одинаковым номером не склеиваются. Если повторы различаются (время, версия, автор…),
 *  остаётся та, что раньше по `compareHistory`, — итог не зависит от порядка прихода. Остальное — в порядке `compareHistory`. Исходный массив не меняется. */
export function dedupeHistory(records: readonly PlanHistoryRecord[]): PlanHistoryRecord[] {
  const best = new Map<string, PlanHistoryRecord>();
  for (const r of records) {
    const k = `${r.jobId}\u0000${r.eventId}`;
    const cur = best.get(k);
    if (!cur || compareHistory(r, cur) < 0) best.set(k, r);
  }
  return [...best.values()].sort(compareHistory);
}

/** Последняя версия плана в истории ОДНОГО задания (записи других заданий не считаются); записей нет — null. */
export function latestVersion(records: readonly PlanHistoryRecord[], jobId: string): number | null {
  let v: number | null = null;
  for (const r of records) if (r.jobId === jobId && (v === null || r.version > v)) v = r.version;
  return v;
}
