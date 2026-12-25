// Даты «Админа» — ОДИН вид на всех его экранах (❓59, владелец: «Админ» — по Лондону, кабинет партнёра — по Москве, `lib/lk/dates.ts`):
// «23 дек», «23 дек, 14:20», «23 дек 2027». Файл уходит в браузер; тест `tests/unit/lk-admin-dates.test.ts`.

export const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"] as const;
const stamp = new Intl.DateTimeFormat("en-GB", { timeZone: "Europe/London", day: "numeric", month: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

function pick(iso: string) {
  const p = Object.fromEntries(stamp.formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return { day: `${Number(p.day)} ${MONTHS[Number(p.month) - 1]}`, year: p.year, time: `${p.hour}:${p.minute}` };
}

/** «23 дек». */
export const fmtDay = (iso: string): string => pick(iso).day;
/** «23 дек, 14:20». */
export const fmtDateTime = (iso: string): string => `${pick(iso).day}, ${pick(iso).time}`;
/** «23 дек 2027». */
export const fmtDate = (iso: string): string => `${pick(iso).day} ${pick(iso).year}`;
