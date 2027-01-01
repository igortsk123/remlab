// К8 «Статус» личного кабинета (план реализации ЛК, задача 009; библиотека макетов К8 «Плашка статуса»): точка 6 px и слово в цветной плашке.
// Четыре состояния плана § 2.5: хорошо, ожидание, внимание, ошибка (в макетах `.pill` + `.ok` / `.gr` / `.wa` / `.er`).
// Состояние различимо и по цвету, и по СЛОВУ: слово есть всегда (пустого текста нет — подставляется слово состояния), точка только украшение для глаза.
// Цвета — из библиотеки `components/base/badges/badges.tsx` (`filledColors`: фон -50, текст -700, кольцо -200, точка -500); своих цветов нет.
// Плашка не нажимается (в Tab не попадает); длинное слово обрезается по ширине места, плашка не выходит за свой блок.

import type { ReactNode } from "react";
import { filledColors } from "@/components/base/badges/badges";
import { cx } from "@/utils/cx";

export type StatusTone = "ok" | "wait" | "warn" | "err";

/** Состояния по порядку плана: хорошо, ожидание, внимание, ошибка. */
export const STATUS_TONES: readonly StatusTone[] = ["ok", "wait", "warn", "err"];

/** Слово состояния по умолчанию — его видно, если страница не дала свой текст. */
export const STATUS_WORD: Record<StatusTone, string> = { ok: "Хорошо", wait: "Ожидание", warn: "Внимание", err: "Ошибка" };

/** Цвет библиотеки для состояния: макет `.ok` — зелёный, `.gr` (ожидание) — серый, `.wa` — жёлтый, `.er` — красный. */
export const STATUS_COLOR = { ok: "success", wait: "gray", warn: "warning", err: "error" } as const;

/** Общий вид плашки (не зависит от состояния): радиус 8, 13/600, строка 18 + отступ 3 = высота 24, боковой отступ 9. */
export const STATUS_BASE = "inline-flex min-h-6 max-w-full min-w-0 items-center gap-1.5 whitespace-nowrap rounded-lg px-[9px] py-[3px] text-[13px] leading-[18px] font-semibold ring-1 ring-inset";

const hasText = (v: ReactNode): boolean => (typeof v === "string" ? v.trim() !== "" : typeof v === "number" ? true : v !== null && v !== undefined && v !== false && v !== true);

export function Status({ tone, children, className }: { tone: StatusTone; children?: ReactNode; className?: string }) {
  const c = filledColors[STATUS_COLOR[tone]];
  return (
    <span data-status={tone} className={cx(STATUS_BASE, c.root, className)}>
      <span aria-hidden="true" className={cx("size-1.5 shrink-0 rounded-full bg-current", c.addon)} />
      <span className="truncate">{hasText(children) ? children : STATUS_WORD[tone]}</span>
    </span>
  );
}
