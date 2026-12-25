// Даты кабинета партнёра — ОДИН вид на всех экранах (правка 1 вердикта d1): «23 дек», «23 дек, 14:20», «22 янв 2027», «24 дек 2026, 19:32».
// По Москве (партнёры из России; месяц тарифной сетки считается так же). Файл уходит в браузер; тест `tests/unit/lk-dates.test.ts`.

export const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"] as const;
const TZ = "Europe/Moscow";
const stamp = new Intl.DateTimeFormat("ru-RU", { timeZone: TZ, day: "numeric", month: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });

function pick(iso: string) {
  const p = Object.fromEntries(stamp.formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return { day: `${Number(p.day)} ${MONTHS[Number(p.month) - 1]}`, year: p.year, time: `${p.hour}:${p.minute}` };
}

/** «23 дек». */
export const fmtDay = (iso: string): string => pick(iso).day;
/** «23 дек, 14:20». */
export const fmtCreated = (iso: string): string => `${pick(iso).day}, ${pick(iso).time}`;
/** «24 дек 2026, 19:32». */
export const fmtStamp = (iso: string): string => `${pick(iso).day} ${pick(iso).year}, ${pick(iso).time}`;
/** «22 янв 2027». */
export const fmtDate = (iso: string): string => `${pick(iso).day} ${pick(iso).year}`;
/** Календарный день без времени и пояса (`2027-01-01`) → «1 янв». */
export const fmtIsoDay = (isoDay: string): string => {
  const [, m, d] = isoDay.split("-").map(Number);
  return `${d} ${MONTHS[m! - 1]}`;
};
