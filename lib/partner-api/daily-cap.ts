// Суточный потолок приёма партнёра (дыра 6, Z130) — чистая часть без базы: её берут и приём (`limit.ts`), и окно «Пакет партнёра» в браузере.
// Потолок не задан владельцем — десятая часть пакета, но не меньше 20. Сутки — по Москве (UTC+3 круглый год, без перехода часов).

export const DAILY_FLOOR = 20;
export const defaultDailyCap = (totalTopups: number): number => Math.max(DAILY_FLOOR, Math.ceil(totalTopups / 10));

const MSK_MS = 3 * 3_600_000;
export const DAY_MS = 86_400_000;
export const mskDayStart = (now: Date): Date => new Date(Math.floor((now.getTime() + MSK_MS) / DAY_MS) * DAY_MS - MSK_MS);
