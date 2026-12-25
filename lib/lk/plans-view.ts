// Экран «Задания» кабинета партнёра (макет T-20261223-lk-dizajn, кадры 2–2г): подписи, фильтры, срок тура словами, «Ваш номер».
// Чистые функции без базы — файл уходит и в браузер, и на сервер (тест `tests/unit/lk-partner-plans.test.ts`).

export type PlanStatus = "done" | "running" | "queued" | "failed" | "cancelled" | "expired" | "revoked";
export type PlanFilter = "all" | "done" | "busy" | "failed" | "expired";

export const PER_PAGE = 20;
export const LABEL_MAX = 64;

export const STATUS_LABEL: Record<PlanStatus, string> = {
  done: "Готово",
  running: "Читается",
  queued: "В очереди",
  failed: "Ошибка",
  cancelled: "Отменено",
  expired: "Истёк срок",
  revoked: "Снято",
};

export const FILTER_LABEL: Record<PlanFilter, string> = { all: "Все", done: "Готово", busy: "В работе", failed: "Ошибка", expired: "Истёк срок" };
export const FILTERS = Object.keys(FILTER_LABEL) as PlanFilter[];

export type PlansQuery = { filter: PlanFilter; q: string; page: number };
export const DEFAULT_QUERY: PlansQuery = { filter: "all", q: "", page: 1 };

/** Адрес запроса → фильтры; незнакомое значение — по умолчанию (в базу ничего чужого не уходит). */
export function parseQuery(sp: URLSearchParams): PlansQuery {
  const f = sp.get("status") ?? "all";
  const page = Number(sp.get("page"));
  return {
    filter: (FILTERS as string[]).includes(f) ? (f as PlanFilter) : "all",
    q: (sp.get("q") ?? "").trim().slice(0, 40),
    page: Number.isInteger(page) && page >= 1 && page <= 100000 ? page : 1,
  };
}

export function toParams(q: PlansQuery): URLSearchParams {
  const sp = new URLSearchParams();
  if (q.filter !== "all") sp.set("status", q.filter);
  if (q.q) sp.set("q", q.q);
  if (q.page > 1) sp.set("page", String(q.page));
  return sp;
}

export const isFiltered = (q: PlansQuery): boolean => q.filter !== "all" || q.q !== "";

/** «Номер задания» на экране — первые 6 знаков нашего номера (как в админке «Все загрузки»); партнёр называет его нам в поддержку. */
export const shortId = (id: string): string => id.slice(0, 6);

/** «Ваш номер»: своё слово партнёра, пусто — не задано. Один пробел-разделитель, без управляющих знаков и переносов; длиннее 64 — отказ (null). */
export function cleanLabel(v: unknown): string | null | undefined {
  if (v === null) return null;
  if (typeof v !== "string") return undefined;
  const s = v.replace(/\s+/g, " ").trim();
  if (s === "") return null;
  if (s.length > LABEL_MAX || /[\u0000-\u001f\u007f<>]/.test(s)) return undefined;
  return s;
}

/** Число + слово: 1 день, 2 дня, 5 дней, 21 день. */
export function daysWord(n: number): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return "дней";
  if (b === 1) return "день";
  if (b >= 2 && b <= 4) return "дня";
  return "дней";
}

/** «осталось 28 дней» / «последний день» / «срок вышел». */
export function leftText(daysLeft: number | null): string | null {
  if (daysLeft === null) return null;
  if (daysLeft <= 0) return "срок вышел";
  if (daysLeft === 1) return "остался 1 день";
  const w = daysWord(daysLeft);
  const left = daysLeft % 10 === 1 && daysLeft % 100 !== 11 ? "остался" : "осталось";
  return `${left} ${daysLeft} ${w}`;
}

// Для партнёров из России — по Москве (как и «месяц» тарифной сетки); на экране «Лимит» даты пока по Лондону, как у всего проекта.
const MSK = "Europe/Moscow";
const MONTHS = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const stamp = new Intl.DateTimeFormat("ru-RU", { timeZone: MSK, day: "numeric", month: "numeric", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
function pick(iso: string) {
  const p = Object.fromEntries(stamp.formatToParts(new Date(iso)).map((x) => [x.type, x.value]));
  return { day: `${Number(p.day)} ${MONTHS[Number(p.month) - 1]}`, year: p.year, time: `${p.hour}:${p.minute}` };
}

/** «23 дек, 14:20» — по Москве, как в «Админе». */
export const fmtCreated = (iso: string): string => {
  const t = pick(iso);
  return `${t.day}, ${t.time}`;
};
/** «24 дек 2026, 19:32» — по Москве. */
export const fmtStamp = (iso: string): string => {
  const t = pick(iso);
  return `${t.day} ${t.year}, ${t.time}`;
};
/** «22 янв 2027» — по Москве. */
export const fmtDate = (iso: string): string => {
  const t = pick(iso);
  return `${t.day} ${t.year}`;
};
