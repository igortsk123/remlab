// Экран «Лимит» (кабинет партнёра, кадры 4, 4а, 4б): подписи, цвет полосы, порог письма, столбики 14 дней — чистые функции без базы
// (файл уходит в браузер; тест `tests/unit/lk-limit-view.test.ts`). Цифры и пороги — из тех же файлов, что у письма и у «Админ → Партнёры».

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
  request: { qty: number; sum: number; at: string } | null;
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

/** Подпись справа над полосой: «30 % израсходовано», «90 % израсходовано · мало». */
export function usedLabel(remaining: number, size: number, state: LimitState): string {
  return `${usedPercent(remaining, size)} % израсходовано${state === "low" ? " · мало" : ""}`;
}

/** Ступени цен для плиток. Первая — «До 100» (кадр 4): пакеты меньше следующей ступени. */
export type Tier = { from: number; rub: number; label: string; qty: number };
export function tiers(): Tier[] {
  const ot = [...PAKETY.ot].sort((a, b) => a.ot - b.ot);
  return ot.map((s, i) => ({
    from: s.ot,
    rub: s.rub,
    label: i === 0 && ot[1] ? `До ${num(ot[1].ot)}` : `От ${num(s.ot)}`,
    qty: i === 0 ? Math.min(50, (ot[1]?.ot ?? 100) - 1) : s.ot,   // что подставляем в окно при нажатии
  }));
}
/** Ступень, на которой стоит текущий пакет (подсветка плитки). */
export const currentTier = (size: number): number => {
  const t = tiers();
  let k = 0;
  t.forEach((x, i) => {
    if (x.from <= Math.max(1, size)) k = i;
  });
  return k;
};

/** Расчёт заявки — ровно то, что получит администратор: штук × цена ступени КП. */
export function quote(qty: number): { qty: number; unit: number; sum: number } {
  const unit = unitPrice(qty);
  return { qty, unit, sum: qty * unit };
}
export const QUICK = [100, 250, 500, 1000, 2000, 5000] as const;
export { MAX_SIZE, PAID_FROM, packKind };

const dm = new Intl.DateTimeFormat("ru-RU", { day: "numeric", month: "short", timeZone: "Europe/London" });
/** «23 дек» — как везде в кабинете. */
export const shortDate = (iso: string): string => dm.format(new Date(iso)).replace(".", "");

/** Высоты столбиков 14 дней, доли 0..1 от самого высокого; нули — 0. */
export function barHeights(days: { n: number }[]): number[] {
  const max = Math.max(0, ...days.map((d) => d.n));
  return days.map((d) => (max > 0 ? d.n / max : 0));
}
export const total14 = (days: { n: number }[]): number => days.reduce((s, d) => s + d.n, 0);
