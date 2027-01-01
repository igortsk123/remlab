// Свежесть данных на пульте владельца (Z4248, план Астры 57 № 1.4; старые номера 987, 422, 437).
// Одна чистая функция: по времени последней работы источника и его порогу даёт «свежо / устарело / нет данных».
// «Нет данных» — отдельное состояние (серое, НИКОГДА не зелёное): нет отметки, отметка не время, порог не задан, время из будущего.
// Пороги магазинов берём из `lib/admin/magaziny/view.ts` (c3 § 3: фиды 3 ч, товары 26 ч), разбор времени — оттуда же (`toIso`); свои числа не выдумываем:
// порог источника без документированного срока (журнал загрузок, конвейер) задаёт вызывающий — решение директора/Астры, не этого файла.
// Правило «старше порога» то же, что в `svezhestOf` (строго больше); отличие одно: там «нет файла» и «устарел» — один флаг, здесь — два разных состояния.

import { FIDY_STALE_H, TOVARY_STALE_H } from "@/lib/admin/magaziny/view";
import { toIso } from "@/lib/admin/magaziny/snimok";

export type Freshness = "svezho" | "ustarelo" | "net_dannyh";

export const FRESHNESS_LABEL: Record<Freshness, string> = { svezho: "Свежо", ustarelo: "Устарело", net_dannyh: "Нет данных" };
/** Цвет плашки: зелёного у «нет данных» быть не может — отключённый источник не должен выглядеть живым. */
export const FRESHNESS_TONE: Record<Freshness, "success" | "warning" | "gray"> = { svezho: "success", ustarelo: "warning", net_dannyh: "gray" };

/** Пороги источников магазинов, часы (один источник истины — `view.ts`). */
export const STALE_AFTER_H = { fidy: FIDY_STALE_H, tovary: TOVARY_STALE_H } as const;

/** На сколько часы источника могут «опережать» наши (запись и чтение на разных машинах): больше — время считаем недостоверным. */
export const CLOCK_SKEW_MS = 5 * 60_000;

const HOUR_MS = 3_600_000;

export type FreshnessOne = {
  state: Freshness;
  /** Возраст отметки, мс; `null` — судить не по чему. Отметка чуть «из будущего» (в пределах CLOCK_SKEW_MS) даёт 0. */
  ageMs: number | null;
  /** Время последней работы, ISO UTC; `null` — нет или не время. */
  last: string | null;
};

const NONE: FreshnessOne = { state: "net_dannyh", ageMs: null, last: null };

/** Свежесть одного источника. `last` — ISO-строка, время из базы («2026-12-29 11:38:39+00») или Date; `now` — ISO/Date/мс «сейчас». */
export function freshnessOf(last: string | Date | null | undefined, staleAfterH: number | null | undefined, now: Date | number): FreshnessOne {
  const iso = last instanceof Date ? (Number.isFinite(last.getTime()) ? last.toISOString() : null) : typeof last === "string" ? toIso(last) : null;
  if (iso === null) return NONE;
  const nowMs = now instanceof Date ? now.getTime() : now;
  if (!Number.isFinite(nowMs)) return { ...NONE, last: iso };
  const diff = nowMs - Date.parse(iso);
  if (diff < -CLOCK_SKEW_MS) return { state: "net_dannyh", ageMs: null, last: iso };
  const ageMs = Math.max(0, diff);
  // без порога судить нельзя: «свежо» без срока — это выдуманная зелёность
  if (typeof staleAfterH !== "number" || !Number.isFinite(staleAfterH) || staleAfterH <= 0) return { state: "net_dannyh", ageMs, last: iso };
  return { state: ageMs > staleAfterH * HOUR_MS ? "ustarelo" : "svezho", ageMs, last: iso };
}

export type FreshnessSource = { id: string; label: string; last: string | Date | null | undefined; staleAfterH: number | null | undefined };
export type FreshnessRow = FreshnessOne & { id: string; label: string; staleAfterH: number | null };

/** Несколько источников пульта: порядок как на входе, у каждого своё состояние. */
export function freshnessOfSources(sources: readonly FreshnessSource[], now: Date | number): FreshnessRow[] {
  return sources.map((s) => ({
    id: s.id,
    label: s.label,
    staleAfterH: typeof s.staleAfterH === "number" && Number.isFinite(s.staleAfterH) ? s.staleAfterH : null,
    ...freshnessOf(s.last, s.staleAfterH, now),
  }));
}

/** «Всё свежо» — только если источники есть и у каждого «свежо»; пустой список зелёным не бывает. */
export const allFresh = (rows: readonly FreshnessRow[]): boolean => rows.length > 0 && rows.every((r) => r.state === "svezho");

/** Сколько источников не «свежо» (устарели или без данных) — для строки «N из M требуют внимания». */
export const notFreshCount = (rows: readonly FreshnessRow[]): number => rows.filter((r) => r.state !== "svezho").length;
