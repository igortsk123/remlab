// Экран «Лимит» (кабинет партнёра, кадры 4, 4а, 4б): подписи, цвет полосы, порог письма, столбики 14 дней — чистые функции без базы
// (файл уходит в браузер; тест `tests/unit/lk-limit-view.test.ts`). Цифры и пороги — из тех же файлов, что у письма и у «Админ → Партнёры».

import { fmtDay, fmtIsoDay } from "@/lib/lk/dates";
import PAKETY from "@/lib/partner-api/pakety.json";
import { PAID_FROM, MAX_SIZE, num, packKind, statusOf, unitPrice, type PackKind } from "@/lib/admin/partners-view";

export type LimitState = "active" | "low" | "exhausted";

export type LimitData = {
  name: string;
  size: number;            // всего пополнено (тест и оплаченное)
  remaining: number;
  pack: PackKind;
  state: LimitState;
  lastTopup: number;       // размер последнего пополнения: от него считается порог 15 %
  issuedAt: string | null; // когда выдано последнее пополнение (ISO)
  lowAt: number;           // письмо уходит, когда остаток стал не больше этого числа
  lowMail: boolean;
  mailSent: boolean;       // письмо «мало» уже ушло после последнего пополнения
  days: { day: string; n: number }[];   // 14 дней по Лондону, от старого к сегодняшнему
  /** Выставленный и ещё не оплаченный счёт (заявка на пополнение) или null. */
  request: { id: number; qty: number; unit: number; sum: number; at: string; nomer: string | null } | null;
  monthBought: number;     // куплено (оплаченное) с 1-го числа месяца по Москве
  monthResetsOn: string;   // «2027-01-01»: когда счёт месяца начнётся заново
  buyer: { name: string; inn: string; kpp: string };   // данные для счёта, введённые раньше (пусто — ещё не вводили)
};

/** Слово по числу: 1 планировка, 2 планировки, 5 планировок. */
export function plural(n: number, one: string, few: string, many: string): string {
  const a = Math.abs(n) % 100;
  const b = a % 10;
  if (a > 10 && a < 20) return many;
  if (b === 1) return one;
  if (b >= 2 && b <= 4) return few;
  return many;
}
export const plan = (n: number): string => `${num(n)}\u00a0${plural(n, "планировка", "планировки", "планировок")}`;

/** Состояние полосы: та же граница, что у письма (`crossedLow`): не больше 15 % последнего пополнения. */
export function stateOf(remaining: number, lastTopup: number): LimitState {
  const s = statusOf(false, remaining, lastTopup);
  return s === "exhausted" ? "exhausted" : s === "low" ? "low" : "active";
}

/** При каком остатке уйдёт письмо: не больше 15 % пополнения, но не меньше 1 (пакет 10 → 1, пакет 100 → 15). */
export const lowAtOf = (lastTopup: number): number => Math.max(1, Math.floor(lastTopup * PAKETY.low_share));

export const PACK_NAME: Record<PackKind, string> = { test: "Тестовый", paid: "Платный" };

/** Доля израсходованного, целые %: 7 из 10 → 30. Пакета нет — 0. */
export const usedPercent = (remaining: number, size: number): number => (size > 0 ? Math.min(100, Math.max(0, Math.round(((size - remaining) / size) * 100))) : 0);

/** Доля остатка, целые %: 7 из 10 → 70. Пакета нет — 0. Полоса показывает именно её. */
export const remainingPercent = (remaining: number, size: number): number => (size > 0 ? 100 - usedPercent(remaining, size) : 0);

/** Сколько потрачено: 10 − 7 → 3 (не меньше 0). */
export const spent = (remaining: number, size: number): number => Math.max(0, size - remaining);

/** Высота столбика за день, % от места под ним: самый высокий — 80 (сверху остаётся число), день с планировками — не ниже 12, пустой день — 0 (рисуем тонкую серую черту). */
export const barPercent = (share: number, n: number): number => (n > 0 ? Math.max(12, Math.round(share * 80)) : 0);

/** Ступень сетки: «от `from` до `to` штук за месяц — `rub` ₽ за штуку». Последняя — без верхней границы (`to` = null). */
export type Tier = { from: number; to: number | null; rub: number; label: string };
export function tiers(): Tier[] {
  const ot = [...PAKETY.ot].sort((a, b) => a.ot - b.ot);
  return ot.map((s, i) => {
    const to = ot[i + 1] ? ot[i + 1]!.ot - 1 : null;
    return { from: s.ot, to, rub: s.rub, label: to === null ? `от\u00a0${num(s.ot)}` : s.ot === to ? String(s.ot) : `${num(s.ot)}–${num(to)}` };
  });
}
/** Номер ступени, в которую попадает сумма «куплено за месяц + эта покупка». */
export function tierIndex(total: number): number {
  let k = 0;
  tiers().forEach((x, i) => {
    if (x.from <= Math.max(1, total)) k = i;
  });
  return k;
}
/** Ступень, по которой партнёр купит ближайшую планировку (подсветка плитки): учитывается всё, что он уже купил в этом месяце. */
export const currentTier = (monthBought: number): number => tierIndex(monthBought + 1);
/** Сколько купить, чтобы попасть в ступень `i`: не меньше 1 (нижние ступени уже пройдены). */
export const qtyForTier = (i: number, monthBought: number): number => Math.max(1, tiers()[i]!.from - monthBought);

/**
 * Расчёт покупки — ровно то, что попадёт в счёт: цена за штуку одна на всю покупку, по ступени суммы «куплено с 1-го числа + эта покупка»
 * (пример владельца: уже купил много → докупает 100 по 130). `toNext` — сколько ещё купить в этой покупке, чтобы цена за штуку упала.
 */
export type Quote = { qty: number; bought: number; total: number; unit: number; sum: number; from: number; nextFrom: number | null; nextRub: number | null; toNext: number | null };
export function quote(qty: number, bought = 0): Quote {
  const total = bought + qty;
  const t = tiers();
  const i = tierIndex(total);
  const unit = unitPrice(total);
  const next = t[i + 1] ?? null;
  return { qty, bought, total, unit, sum: qty * unit, from: t[i]!.from, nextFrom: next?.from ?? null, nextRub: next?.rub ?? null, toNext: next ? next.from - total : null };
}
export const QUICK = [10, 50, 100, 250, 500, 1000] as const;

const MONTH = new Intl.DateTimeFormat("ru-RU", { month: "long", timeZone: "Europe/Moscow" });
/** «декабрь» — месяц тарифа по Москве (нужен и в тексте счёта). */
export const monthName = (d: Date = new Date()): string => MONTH.format(d);
/** «1 янв» — день, когда счёт «куплено за месяц» начинается заново (`2027-01-01`). */
export const resetLabel = (isoDay: string): string => fmtIsoDay(isoDay);
export { MAX_SIZE, PAID_FROM, packKind };

/** «23 дек» — как везде в кабинете (`lib/lk/dates.ts`). */
export const shortDate = fmtDay;

/** Высоты столбиков 14 дней, доли 0..1 от самого высокого; нули — 0. */
export function barHeights(days: { n: number }[]): number[] {
  const max = Math.max(0, ...days.map((d) => d.n));
  return days.map((d) => (max > 0 ? d.n / max : 0));
}
export const total14 = (days: { n: number }[]): number => days.reduce((s, d) => s + d.n, 0);

/** Две главные цифры экрана «Лимит»: крупно — сколько ОСТАЛОСЬ, полоса залита на долю ОСТАТКА, под ней — «потрачено». */
export function limitNumbers(remaining: number, size: number): { big: number; of: number; spent: number; barPercent: number } {
  return { big: remaining, of: size, spent: spent(remaining, size), barPercent: remainingPercent(remaining, size) };
}

/** Легенда «Мало»: то же число, что в «Письмо придёт, когда останется N» (`lowAt`); письмо выключено — без слов про письмо. */
export const legendLow = (lowAt: number, lowMail: boolean): string => `осталось ${num(lowAt)} и меньше${lowMail ? ", пишем письмо" : ""}`;
