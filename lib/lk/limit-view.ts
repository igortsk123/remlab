// Экран «Лимит» (кабинет партнёра, кадры 4, 4а, 4б): подписи, цвет полосы, порог письма, столбики 14 дней — чистые функции без базы
// (файл уходит в браузер; тест `tests/unit/lk-limit-view.test.ts`). Цифры и пороги — из тех же файлов, что у письма и у «Админ → Партнёры».

import USLOVIYA from "@/lib/lk/usloviya.json";
import { fmtDay } from "@/lib/lk/dates";
import PAKETY from "@/lib/partner-api/pakety.json";
import { MAX_SIZE, num, statusOf, unitPrice, type PackKind } from "@/lib/admin/partners-view";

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
  /** Пакеты по сроку: ближайшее сгорание первым (списываем с него, п. 2.5 договора): сколько в каждом осталось. Цена у платного — из журнала. */
  packages: PackageLeft[];
  /** Сгорело всего (строки журнала «Сгорело N»): в «потрачено» не входит. */
  burned: number;
  /** Ближайшее сгорание: сколько планировок и когда (ISO). null — сгорать нечему. */
  nearest: { at: string; qty: number } | null;
  buyer: { name: string; inn: string; kpp: string };   // данные для счёта, введённые раньше (пусто — ещё не вводили)
  /** Договора нет — счёт не выставить: «Пополнить» неактивна, под ней подпись (Z177-n46). Считает сервер тем же `dogovorOf`, по которому отказывает `no_contract`. */
  needContract: boolean;
};

/** Подпись у неактивной «Пополнить», пока у компании нет договора (Z177-n46). Кабинет по-русски; en — пара для второго языка. */
export const NO_CONTRACT_TEXT = {
  ru: "Счёт выставим после договора — обратитесь к менеджеру.",
  en: "We’ll issue an invoice once the contract is signed — please contact your manager.",
} as const;

/** Одно пополнение журнала: вид (тест / оплачено / компенсация по претензии), размер, цена за штуку (только у платного). */
export type PackageRow = { id: number; kind: "test" | "paid" | "comp"; qty: number; price: number | null; at: string };
/** Пакет с остатком (срок 12 месяцев, п. 2.5.1 договора): `expiresAt` — когда сгорает остаток, `burned` — сколько уже сгорело. Считает база: `lib/partner-api/srok.ts`. */
export type PackageLeft = PackageRow & { left: number; expiresAt: string; burned: number };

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

/** Ступень сетки: «от `from` до `to` штук в пакете — `rub` ₽ за штуку». Последняя — без верхней границы (`to` = null). */
export type Tier = { from: number; to: number | null; rub: number; label: string };
export function tiers(): Tier[] {
  const ot = [...PAKETY.ot].sort((a, b) => a.ot - b.ot);
  return ot.map((s, i) => {
    const to = ot[i + 1] ? ot[i + 1]!.ot - 1 : null;
    return { from: s.ot, to, rub: s.rub, label: to === null ? `от\u00a0${num(s.ot)}` : s.ot === to ? String(s.ot) : `${num(s.ot)}–${num(to)}` };
  });
}
/** Номер ступени, в которую попадает объём пакета. */
export function tierIndex(qty: number): number {
  let k = 0;
  tiers().forEach((x, i) => {
    if (x.from <= Math.max(1, qty)) k = i;
  });
  return k;
}
/** Сколько взять, чтобы попасть в ступень `i`: её нижняя граница. */
export const qtyForTier = (i: number): number => tiers()[i]!.from;

/**
 * Расчёт покупки — ровно то, что попадёт в счёт (п. 2.1–2.2 договора): цена за штуку — по ступени ОБЪЁМА ЭТОГО пакета и фиксируется на весь пакет;
 * прежние покупки и месяц в расчёт не входят (владелец 25.12, TG 5547). Цена — `unitPrice`, одна на кабинет, окно «Админ» и журнал.
 * `toNext` — сколько ещё взять в этом пакете, чтобы цена за штуку упала.
 */
export type Quote = { qty: number; unit: number; sum: number; from: number; nextFrom: number | null; nextRub: number | null; toNext: number | null };
export function quote(qty: number): Quote {
  const t = tiers();
  const i = tierIndex(qty);
  const next = t[i + 1] ?? null;
  return { qty, unit: unitPrice(qty), sum: qty * unitPrice(qty), from: t[i]!.from, nextFrom: next?.from ?? null, nextRub: next?.rub ?? null, toNext: next ? next.from - qty : null };
}
export const QUICK = [10, 50, 100, 250, 500, 1000] as const;

/** Название услуги в счёте, письмах и кабинете — по предмету договора (п. 1.1): без «генерации 3D» и без месяца. */
/** Название позиции счёта и УПД — как в назначении платежа договора: «Лицензионное вознаграждение, Пакет N шт.» (название — `usloviya.json`). */
export const uslugaName = (qty: number): string => `${USLOVIYA.usluga}, Пакет ${num(qty).replace(/\u00a0/g, " ")} шт.`;
export { MAX_SIZE };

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

/** Легенда «Мало»: полоса окрашивается, когда осталось не больше 15 % последнего пополнения (`lowAt`). Письмо с ней не связано: оно идёт по темпу расхода (Приложение № 2, п. 9), поэтому слов про письмо нет. */
// eslint-disable-next-line @typescript-eslint/no-unused-vars
export const legendLow = (lowAt: number, _lowMail?: boolean): string => `осталось ${num(lowAt)} и меньше`;
