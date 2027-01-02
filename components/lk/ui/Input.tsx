"use client";

// К3 «Поле» (план Астры № 004, Z3172): одно поле ввода для всех экранов кабинета — пустое, заполненное, с ошибкой, только для чтения.
// Строится на базовом `components/base/input/input` (react-aria TextField): подпись связана с полем (`<label for>`), подсказка и ошибка — через
// `aria-describedby`, ошибка — `aria-invalid`; своих цветов, размеров и копий поля здесь нет.
// Что добавлено сверх базового:
//  • подпись обязательна (поля без подписи читалка не назовёт, а владелец не поймёт, что вводить);
//  • ошибка читается тремя признаками сразу: текст под полем, значок рядом с текстом и красная рамка (не только цвет); текст ошибки заменяет подсказку;
//  • значение при появлении и снятии ошибки не трогается: компонент его не хранит, не сбрасывает и не перемонтируется (нет `key`), поле остаётся тем же;
//  • «только чтение» — поле в табуляции и копируется, но не правится (не «недоступно»: недоступное не получает фокус и бледное);
//  • длинная подпись, ошибка и подсказка переносятся внутри границ поля (на 375 не вылезают);
//  • пример в пустом поле (placeholder) — цветом `text-tertiary`, а не базовым `text-placeholder`: тот в тёмной теме даёт 4,1:1 (< 4,5:1).
// Цель нажатия ≥ 44 px на телефоне даёт `CELI44_H` базового поля; кольцо фокуса 2 px — базовое (`ring-2 ring-brand`).

import type { ReactNode } from "react";
import { AlertCircle } from "@untitledui/icons";
import { Input as BaseInput, type InputProps as BaseInputProps } from "@/components/base/input/input";
import { cx } from "@/utils/cx";

export type FieldState = "empty" | "filled" | "error" | "readonly";

export const FIELD_STATES: readonly FieldState[] = ["empty", "filled", "error", "readonly"];

/** Есть ли что показать: пустая строка, пробелы, null, false и «ничего» — это «ошибки нет» (пустого красного текста не бывает). */
export function hasText(x: ReactNode): boolean {
  if (typeof x === "string") return x.trim() !== "";
  return x !== undefined && x !== null && x !== false;
}

/** Состояние поля для разметки и проверок: ошибка важнее всего, затем только чтение, затем заполнено или пусто. */
export function fieldState(p: { value?: string; defaultValue?: string; error?: ReactNode; isReadOnly?: boolean }): FieldState {
  if (hasText(p.error)) return "error";
  if (p.isReadOnly) return "readonly";
  return (p.value ?? p.defaultValue ?? "") === "" ? "empty" : "filled";
}

export interface FieldInputProps extends Omit<BaseInputProps, "label" | "hint" | "isInvalid" | "validate" | "validationBehavior" | "className"> {
  /** Класс корня поля — строкой (функцией от состояния не бывает: состояние поля задаёт сам компонент). */
  className?: string;
  /** Подпись над полем — обязательна. */
  label: string;
  /** Текст ошибки: есть — поле красное и в ошибке, подсказка на его месте не показывается. */
  error?: ReactNode;
  /** Поле помечено ошибочным (красная рамка, aria-invalid), а текста ошибки под ним нет: текст показан у соседнего поля (Z4044 — вход: ошибка одна на два поля, как в прежней форме). Сам текст и значок — только через `error`. */
  invalid?: boolean;
  /** Подсказка под полем (когда ошибки нет). */
  hint?: ReactNode;
}

export function Input({ label, error, invalid = false, hint, className, wrapperClassName, inputClassName, isReadOnly, value, defaultValue, ...rest }: FieldInputProps) {
  const hasError = hasText(error);
  const bad = hasError || invalid;
  const state = bad ? "error" : fieldState({ value, defaultValue, error, isReadOnly });
  const shown: ReactNode = hasError ? (
    <span className="flex items-start gap-1.5">
      <AlertCircle aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <span className="min-w-0">{error}</span>
    </span>
  ) : hint;
  const dataProps = { "data-field-state": state } as Record<string, string>;
  return (
    <BaseInput
      {...rest}
      {...dataProps}
      label={label}
      value={value}
      defaultValue={defaultValue}
      isReadOnly={isReadOnly}
      isInvalid={bad}
      validationBehavior="aria"
      hint={hasText(shown) ? shown : undefined}
      className={cx("min-w-0 max-w-full [overflow-wrap:anywhere]", className)}
      // пример внутри пустого поля читается не ниже 4,5:1 и в тёмной теме (у базового `text-placeholder` там 4,1:1); от введённого значения (`text-primary`) он всё равно светлее
      inputClassName={cx("placeholder:text-tertiary", inputClassName)}
      wrapperClassName={cx(bad && "ring-error", isReadOnly && !bad && "bg-secondary", wrapperClassName)}
    />
  );
}

Input.displayName = "LkInput";
