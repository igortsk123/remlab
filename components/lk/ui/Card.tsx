"use client";

// К5. Карточка — общий компонент кабинетов (план Астры, задача №006; макет: biblioteka-komponentov.md § К5, Р7 «в „воздухе“ верно 24/16»).
// Вид одинаковый на всех экранах: фон bg-primary, рамка 1 px border-secondary, радиус 16, тень 0 1px 2px rgb(16 24 40/.05),
// внутри 24 на любой ширине (как в макетах M2, M4, M9d на 375; гайд требует не меньше 16), промежуток между блоками 16, колонкой.
// Состояния: обычная · раскрытая (expandable: заголовок-кнопка ≥ 44, aria-expanded, тело прячется) · выделенная (selected: кольцо 2 px цветом кнопки кабинета).
// Заголовок и действия стоят в одном ряду и переносятся (flex-wrap), поэтому не перекрываются на 375: заголовок сжимается и переносит слова, действия уходят строкой ниже.
// Действия (кнопки) — СОСЕДИ кнопки-заголовка, не внутри неё: вложенных нажимаемых элементов нет.

import { createElement, useId, type ReactNode } from "react";

export type CardProps = {
  /** Заголовок карточки; нет — карточка без шапки (только содержимое). */
  title?: ReactNode;
  /** Уровень заголовка в странице (по умолчанию 2). */
  headingLevel?: 2 | 3 | 4;
  /** Короткая подпись под заголовком. */
  hint?: ReactNode;
  /** Кнопки справа в шапке (на узком экране переносятся строкой ниже). */
  actions?: ReactNode;
  /** Выделенная карточка (выбранный партнёр, текущий пакет). */
  selected?: boolean;
  /** Раскрывающаяся: тело показывается только при expanded. Нужен title. */
  expandable?: boolean;
  expanded?: boolean;
  onExpandedChange?: (next: boolean) => void;
  /** Тег корня: section по умолчанию; li — когда карточки лежат в списке. */
  as?: "section" | "div" | "li";
  className?: string;
  children?: ReactNode;
};

/** Классы корня — вынесены, чтобы тест видел «единый вид» без разбора разметки. */
export const CARD_ROOT = "flex min-w-0 flex-col gap-4 rounded-2xl border border-secondary bg-primary p-6 shadow-[0_1px_2px_rgb(16_24_40/0.05)]";
export const CARD_SELECTED = "ring-2 ring-[color:var(--color-bg-brand-solid)]";
const HEAD = "flex min-w-0 flex-wrap items-center justify-between gap-x-4 gap-y-2";
const TITLE = "min-w-0 flex-[1_1_9rem] break-words text-lg font-semibold text-primary";
const TOGGLE = "flex min-h-11 w-full min-w-0 items-center justify-between gap-2 rounded-lg text-left outline-focus-ring focus-visible:outline-2 focus-visible:outline-offset-2";

export function Card({ title, headingLevel = 2, hint, actions, selected = false, expandable = false, expanded = false, onExpandedChange, as = "section", className = "", children }: CardProps) {
  const bodyId = useId();
  const open = !expandable || expanded;
  const head = title === undefined || title === null ? null : (
    createElement(`h${headingLevel}`, { className: expandable ? "min-w-0 flex-[1_1_9rem] text-lg font-semibold text-primary" : TITLE }, expandable ? (
      <button type="button" className={TOGGLE} aria-expanded={open} aria-controls={bodyId} onClick={() => onExpandedChange?.(!open)}>
        <span className="min-w-0 break-words">{title}</span>
        <span aria-hidden="true" className={`flex-none text-tertiary transition-transform ${open ? "rotate-180" : ""}`}>▾</span>
      </button>
    ) : title)
  );
  return createElement(
    as,
    { className: `${CARD_ROOT}${selected ? ` ${CARD_SELECTED}` : ""}${className ? ` ${className}` : ""}`, "data-selected": selected ? "true" : undefined, "data-card": "" },
    (head || actions) && (
      <div className={HEAD} data-card-head="">
        {head}
        {actions ? <div className="flex flex-none flex-wrap items-center gap-2" data-card-actions="">{actions}</div> : null}
      </div>
    ),
    hint ? <p className="text-sm text-tertiary" data-card-hint="">{hint}</p> : null,
    <div id={bodyId} hidden={!open} className="flex min-w-0 flex-col gap-4" data-card-body="">{children}</div>,
  );
}
