// Рабочие дни для сроков подписки (Приложение № 2: «ближайший рабочий день», «за 5 рабочих дней», «не позднее 2 рабочих дней»).
// Даты — строки «ГГГГ-ММ-ДД» по Москве: календарный день без часового пояса, поэтому арифметика на UTC-полуночи.

import KALENDAR from "@/lib/subscription/kalendar.json";

const DAY_MS = 86_400_000;
const off = new Set<string>(Object.entries(KALENDAR).filter(([k]) => /^\d{4}$/.test(k)).flatMap(([, v]) => v as string[]));

const toMs = (d: string): number => Date.parse(`${d}T00:00:00Z`);
const fromMs = (ms: number): string => new Date(ms).toISOString().slice(0, 10);

/** Верная ли дата «ГГГГ-ММ-ДД» (30 февраля — нет). */
export const validDate = (d: unknown): d is string => typeof d === "string" && /^\d{4}-\d{2}-\d{2}$/.test(d) && Number.isFinite(toMs(d)) && fromMs(toMs(d)) === d;

export const addDays = (d: string, n: number): string => fromMs(toMs(d) + n * DAY_MS);

/** Рабочий день: не суббота, не воскресенье и не в списке нерабочих. */
export function isBusinessDay(d: string): boolean {
  const wd = new Date(toMs(d)).getUTCDay();
  return wd !== 0 && wd !== 6 && !off.has(d);
}

/** Сам день, если он рабочий, иначе ближайший следующий рабочий. */
export function nextBusinessDayOnOrAfter(d: string): string {
  let x = d;
  while (!isBusinessDay(x)) x = addDays(x, 1);
  return x;
}

/** Сдвиг на `n` рабочих дней (n > 0 — вперёд, n < 0 — назад); день отсчёта может быть и нерабочим. */
export function shiftBusinessDays(d: string, n: number): string {
  const step = n < 0 ? -1 : 1;
  let x = d;
  for (let left = Math.abs(n); left > 0; ) {
    x = addDays(x, step);
    if (isBusinessDay(x)) left--;
  }
  return x;
}

/** Первое число месяца даты. */
export const monthOf = (d: string): string => `${d.slice(0, 7)}-01`;
export const addMonths = (m: string, n: number): string => {
  const [y, mo] = m.split("-").map(Number) as [number, number];
  const t = y * 12 + (mo - 1) + n;
  return `${Math.floor(t / 12)}-${String((t % 12) + 1).padStart(2, "0")}-01`;
};

/** День счёта месяца `month` (первое число) при числе `day` 1–28: само число или ближайший следующий рабочий день. */
export function invoiceDate(month: string, day: number): string {
  return nextBusinessDayOnOrAfter(`${month.slice(0, 8)}${String(day).padStart(2, "0")}`);
}

/** Сегодняшний день по Москве. */
export const moscowToday = (now = new Date()): string => new Intl.DateTimeFormat("sv-SE", { timeZone: "Europe/Moscow" }).format(now);

export const ruDate = (d: string): string => `${d.slice(8, 10)}.${d.slice(5, 7)}.${d.slice(0, 4)}`;
/** «1 декабря 2026» — дата словами, без «г.» (договор в «Админ → Подписки», Z177-n49). */
export const ruDateLong = (d: string): string =>
  new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "long", year: "numeric", timeZone: "UTC" }).format(new Date(`${d}T00:00:00Z`)).replace(/\s*г\.$/, "");
