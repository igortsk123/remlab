// Поле «Общая площадь квартиры» на /try (владелец TG 5917, 16.12.2026): одна строка под загрузкой, НЕ обязательное — без него план строится.
// Число человека уходит в текст объявления (`listing`) строкой, которую разбирает `tools/floorplan/listing.py:total_area`
// («Общая площадь: 45 м²» / «Total area: 45 m²»). Модуль без серверных зависимостей — им пользуется форма (`UploadForm`) и тест.

import type { TrialLang } from "@/lib/trial/i18n";

/** Число м²: 1–4 цифры целой части и до двух знаков после запятой/точки; «45», «45,5», «45.50». */
const AREA = /^(\d{1,4})(?:[.,](\d{1,2}))?$/;
export const AREA_MAX_M2 = 5000;

export type AreaResult = { ok: true; m2: number | null } | { ok: false };

/** Что ввёл человек → число или «пусто» (null — не указал, это нормально) или «не число». Пробелы по краям и «м²» в конце — не ошибка. */
export function parseArea(raw: string | null | undefined): AreaResult {
  const s = String(raw ?? "").trim().replace(/\s*(?:м²|м2|кв\.?\s*м|m²|m2|sq\.?\s*m)\.?$/i, "").trim();
  if (!s) return { ok: true, m2: null };
  const m = AREA.exec(s);
  if (!m) return { ok: false };
  const v = Number(`${m[1]}.${m[2] ?? "0"}`);
  return v > 0 && v <= AREA_MAX_M2 ? { ok: true, m2: v } : { ok: false };
}

/** Строка про площадь для текста объявления; нет числа — пустая. */
export function areaLine(m2: number | null, lang: TrialLang): string {
  if (m2 === null) return "";
  return lang === "en" ? `Total area: ${m2} m²` : `Общая площадь: ${String(m2).replace(".", ",")} м²`;
}

/** Текст `listing` для загрузки: ссылка Этажей из имени файла (если есть) и строка площади — каждая с новой строки. */
export function listingText(link: string, m2: number | null, lang: TrialLang): string {
  return [link.trim(), areaLine(m2, lang)].filter(Boolean).join("\n");
}
