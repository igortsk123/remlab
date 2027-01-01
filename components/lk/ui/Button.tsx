"use client";

import type { FC, ReactElement, ReactNode } from "react";
import React from "react";
import { Button as BaseButton } from "@/components/base/buttons/button";
import { cx } from "@/utils/cx";

// К1 «Кнопка» общего набора кабинета (план Астры, задача 002; спека — `maket-vse/sostoyaniya-komponentov.md` § 1): одна кнопка на все экраны ЛК и Админа.
// Тонкая обёртка над боевой `components/base/buttons/button.tsx` (React Aria: клавиатура, фокус, ожидание): свои здесь только договорённости кабинета —
// 5 состояний (обычная, главная, ожидание, недоступная, опасное действие), высота и ширина цели не меньше 44 на любом экране, текст 15/600, кольцо фокуса 2 px.
// Цвет главной кнопки здесь НЕ записан: его даёт токен `--color-lk-accent` (`styles/brand.css`), включается меткой `data-celi44` раскладок кабинета.
// На экране — одна главная кнопка (бриф «воздуха»); кнопки одного ряда — одного размера (всегда один размер, выбора нет).

/** plain — обычная (светлая, рамка), main — главная (бренд), danger — опасное действие (белая, красные рамка и текст). */
export type ButtonKind = "plain" | "main" | "danger";

/** Вид кнопки кабинета → цвет боевой кнопки. Опасная — вторичная красная (макет M9b «Убрать»), не залитая: заливка красным — для необратимого, в кабинете такого нет. */
export const KIND_COLOR = { plain: "secondary", main: "primary", danger: "secondary-destructive" } as const;

/** Общий вид: цель ≥ 44×44 на ПК и телефоне, отступ 16 по бокам, шрифт 15/600, без переноса; кольцо фокуса 2 px цветом brand-700 (контраст с фоном 7,17:1) с отступом 2 px. */
export const BUTTON_CLASS = "min-h-11 min-w-11 px-4 text-[15px] font-semibold whitespace-nowrap focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-(--color-brand-700)";

/** Цвета вида поверх боевой кнопки — только токены кабинета (`styles/brand.css`, спека § 1), записанных цветов здесь нет.
 *  Обычная: рамка 3,33:1 (у боевой secondary — 1,19:1). Опасная: белый фон, рамка 3,76:1, текст 6,57:1. Главная — как у боевой (вид не меняем). */
export const KIND_CLASS = {
    plain: "ring-(color:--color-lk-control-border)",
    main: "",
    danger: "bg-(color:--color-lk-danger-bg) text-(color:--color-lk-danger-text) ring-(color:--color-lk-danger-border)",
} as const;

/** Недоступная — не «полупрозрачная» (opacity-50 давал 2,57:1 у обычной и 2,05:1 у главной), а свой фон и текст: 6,11:1, без рамки и тени, в наведении не меняется.
 *  И `disabled:` (кнопка), и `data-disabled:` (ссылка React Aria). */
export const DISABLED_CLASS = [
    "disabled:opacity-100 disabled:bg-(color:--color-lk-disabled-bg) disabled:text-(color:--color-lk-disabled-text) disabled:ring-transparent disabled:shadow-none disabled:before:border-transparent",
    "disabled:hover:bg-(color:--color-lk-disabled-bg) disabled:hover:text-(color:--color-lk-disabled-text) disabled:*:data-icon:text-(color:--color-lk-disabled-text)",
    "data-disabled:opacity-100 data-disabled:bg-(color:--color-lk-disabled-bg) data-disabled:text-(color:--color-lk-disabled-text) data-disabled:ring-transparent data-disabled:shadow-none data-disabled:before:border-transparent",
    "data-disabled:hover:bg-(color:--color-lk-disabled-bg) data-disabled:hover:text-(color:--color-lk-disabled-text) data-disabled:*:data-icon:text-(color:--color-lk-disabled-text)",
].join(" ");

export type ButtonProps = {
    kind?: ButtonKind;
    /** Ожидание ответа: рисует спиннер, повторное нажатие и повторная отправка формы не проходят; фокус остаётся на кнопке. */
    pending?: boolean;
    /** Недоступна: из клавиатурного обхода выпадает (так задумано: «Отключённая в фокус не берётся»). */
    disabled?: boolean;
    /** Ссылка вместо кнопки (переход по адресу). */
    href?: string;
    type?: "button" | "submit" | "reset";
    onPress?: () => void;
    iconLeading?: FC<{ className?: string }> | ReactNode;
    iconTrailing?: FC<{ className?: string }> | ReactNode;
    className?: string;
    id?: string;
    "aria-label"?: string;
    children?: ReactNode;
};

/** Что на самом деле отдаётся боевой кнопке. Чистая функция — вся логика «ожидание блокирует повтор» здесь, чтобы проверять её без браузера. */
export function buttonProps(p: ButtonProps) {
    const link = p.href !== undefined;
    const pending = !!p.pending;
    const disabled = !!p.disabled;
    // У кнопки ожидание держит React Aria (`isPending`: нажатия глушатся, фокус остаётся). У ссылки такого нет — там и ожидание, и «недоступна» снимают адрес.
    const blocked = link ? pending || disabled : disabled;
    const busy = pending || disabled;
    return {
        link,
        href: p.href,
        color: KIND_COLOR[p.kind ?? "plain"],
        size: "md" as const,
        isLoading: pending,
        isDisabled: blocked,
        // В ожидании «submit» превращается в «button»: Enter и клик больше не отправляют форму второй раз.
        type: pending ? ("button" as const) : (p.type ?? ("button" as const)),
        onPress: busy ? undefined : p.onPress,
        className: cx(BUTTON_CLASS, KIND_CLASS[p.kind ?? "plain"], DISABLED_CLASS, p.className),
    };
}

export function Button(p: ButtonProps): ReactElement {
    const b = buttonProps(p);
    const common = {
        color: b.color, size: b.size, isLoading: b.isLoading, isDisabled: b.isDisabled, onPress: b.onPress, className: b.className,
        iconLeading: p.iconLeading, iconTrailing: p.iconTrailing, id: p.id, "aria-label": p["aria-label"],
    };
    if (b.link) return <BaseButton {...common} href={b.href as string}>{p.children}</BaseButton>;
    return <BaseButton {...common} type={b.type}>{p.children}</BaseButton>;
}
