// Пределы API одного партнёра: одновременных запросов, действующих ключей, порог «за 10 минут». Числа по умолчанию — `predely.json`;
// у партнёра свои значения в `partners.api_*` (задаёт только админ, `lib/admin/predely.ts`). Пусто = по умолчанию; порог «за 10 минут» пусто = выключен.

import PREDELY from "@/lib/partner-api/predely.json";

export type Predely = { concurrent: number; keys: number; rate10: number | null };
export type PredelyRow = { api_concurrent: number | null; api_keys_max: number | null; api_rate10: number | null };

export const PREDELY_DEFAULT: Predely = { concurrent: PREDELY.concurrent, keys: PREDELY.keys, rate10: PREDELY.rate10 };
export const PREDELY_MAX: number = PREDELY.max;
/** Сигнал директору «партнёр за сутки принял больше N» (Z152-n2, ❓41): приём не ограничивает (`limit.ts:bigDaySignal`). Общее число для всех партнёров. */
export const UNUSUAL_PER_DAY: number = PREDELY.unusualPerDay;

/** Предел партнёра из строки `partners`: своё число, а нет — умолчание. */
export function predelyOf(r: Partial<PredelyRow> | null | undefined): Predely {
  return {
    concurrent: r?.api_concurrent ?? PREDELY_DEFAULT.concurrent,
    keys: r?.api_keys_max ?? PREDELY_DEFAULT.keys,
    rate10: r?.api_rate10 ?? PREDELY_DEFAULT.rate10,
  };
}

/** Число из окна админа (число или строка цифр): целое от 1 до `PREDELY_MAX`; `null`/пусто — «по умолчанию» (поле очищено). Остальное — ошибка (`undefined`). */
export function cleanPredel(v: unknown, max = PREDELY_MAX): number | null | undefined {
  const n = typeof v === "string" ? (v.trim() === "" ? null : /^\d{1,7}$/.test(v.trim()) ? Number(v.trim()) : NaN) : v;   // окно шлёт строки: "7", " 7 ", ""
  if (n === null) return null;                                                               // поле не прислано (undefined) — не «по умолчанию», а ошибка
  return typeof n === "number" && Number.isInteger(n) && n >= 1 && n <= max ? n : undefined;
}
