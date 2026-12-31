// К4 «Плитка с цифрой» (план Астры, строка 005; библиотека компонентов `maket-vse/biblioteka-komponentov.md`, К4 и Р6): один вид для всех кабинетов —
// радиус 16, внутри 16 (с 640 px — 24), цифра 30/38 табличными цифрами, подпись 14 под ней, пометка 12.
// Четыре состояния, и они различимы не только цветом:
//  • число     — «23 009»;
//  • ноль      — «0» обычным цветом: данные есть, их ноль (не путать с «данных нет»);
//  • нет данных — «—» и подпись «нет данных» (число неизвестно: снимка нет, источник молчит); ноль в этом состоянии не рисуется никогда;
//  • внимание  — число > 0 красным и с невидимой для глаза, но читаемой экранным чтением припиской «требует внимания»; для нуля и «нет данных» не включается:
//                «Требуют внимания: 0» — это хорошо, красным его быть не должно.
// Длинное число не режется и не уезжает за край: шрифт уменьшается по длине записи (30 → 24 → 16), число не переносится.
// Только семантические токены дизайн-системы (ui-rules): сырых цветов и своих `rounded-*`/`p-*` у экранов быть не должно — они берут плитку отсюда.

import type { ReactNode } from "react";
import { cx } from "@/utils/cx";

export type StatTileState = "value" | "zero" | "empty" | "attention";

const NBSP = "\u00a0";

/** Число — конечное; всё прочее (null, undefined, NaN, ±Infinity) считается «данных нет». Ноль — это число. */
export const hasNumber = (v: unknown): v is number => typeof v === "number" && Number.isFinite(v);

/** «23 009», «1 234 567,5»: разряды отделены неразрывным пробелом (цифры не рвутся на две строки), дробная часть — до двух знаков. */
export function formatTileNumber(n: number): string {
  return new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 }).format(n).replace(/\s/g, NBSP);
}

/** Состояние плитки по значению. «Внимание» — только для числа больше нуля. */
export function tileState(value: number | null | undefined, attention = false): StatTileState {
  if (!hasNumber(value)) return "empty";
  if (value === 0) return "zero";
  return attention && value > 0 ? "attention" : "value";
}

/** Размер цифры по длине записи вместе с разрядными пробелами. Расчёт — на самую узкую плитку (375 px, две в ряд: внутри 132 px) и на самый широкий
 * из проверенных шрифтов (DejaVu Sans, цифры шире, чем у Inter): число занимает не больше 0,92 внутренней ширины.
 * ≤6 знаков («23 009») — 30/38 · ≤8 («234 567») — 24/32 · ≤9 («1 234 567») — 20/30 · ≤11 («12 345 678») — 16/24 · ≤14 («12 345 678 901») — 14/20 · длиннее — 12/18
 * (запас до 17 знаков — 13-значное число; больше в плитке не бывает). Размер один на все ширины экрана — плитки в одном ряду не прыгают. */
export function valueSize(text: string): string {
  const n = text.length;
  if (n <= 6) return "text-display-sm";
  if (n <= 8) return "text-display-xs";
  if (n <= 9) return "text-xl";
  if (n <= 11) return "text-md";
  if (n <= 14) return "text-sm";
  return "text-xs";
}

export type StatTileProps = {
  /** Подпись под цифрой («Товаров», «Требуют внимания»). */
  label: string;
  /** Число; 0 — это ноль, null/undefined — «данных нет». */
  value: number | null | undefined;
  /** Включает красный «внимание», когда число больше нуля. */
  attention?: boolean;
  /** Пометка под подписью («из них принято 12»); в состоянии «нет данных» вместо неё — `emptyText`. */
  note?: ReactNode;
  /** Слова вместо числа, когда данных нет. */
  emptyText?: string;
  /** Что услышит экранное чтение у числа в состоянии «внимание». */
  attentionText?: string;
  className?: string;
};

export function StatTile({ label, value, attention = false, note, emptyText = "нет данных", attentionText = "требует внимания", className }: StatTileProps) {
  const state = tileState(value, attention);
  const text = hasNumber(value) ? formatTileNumber(value) : "";
  return (
    // Порядок в разметке — подпись, число, пометка (так читает экран); на глаз число стоит выше подписи (order).
    <dl className={cx("grid min-w-0 content-start gap-1 rounded-2xl border border-secondary bg-primary p-4 shadow-xs sm:p-6", className)} data-testid="lk-stat-tile" data-state={state}>
      <dt className="order-2 break-words text-sm text-tertiary">{label}</dt>
      {state === "empty" ? (
        <dd className="order-1 m-0 whitespace-nowrap text-display-sm font-semibold text-quaternary" data-testid="lk-stat-value">
          <span aria-hidden="true">—</span>
          <span className="sr-only">{emptyText}</span>
        </dd>
      ) : (
        <dd
          className={cx("order-1 m-0 whitespace-nowrap font-semibold tabular-nums", valueSize(text), state === "attention" ? "text-error-primary" : "text-primary")}
          data-testid="lk-stat-value"
        >
          {text}
          {state === "attention" && <span className="sr-only">, {attentionText}</span>}
        </dd>
      )}
      {state === "empty" ? (
        <dd className="order-3 m-0 text-xs text-tertiary" aria-hidden="true" data-testid="lk-stat-note">{emptyText}</dd>
      ) : (
        note != null && note !== "" && <dd className="order-3 m-0 break-words text-xs text-tertiary" data-testid="lk-stat-note">{note}</dd>
      )}
    </dl>
  );
}
