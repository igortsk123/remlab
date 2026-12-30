"use client";

// Переключатель-фильтр («Все · Покупки · Расход…», «Ждут оплаты · Оплачены · Все»): одна группа кнопок из дизайн-системы
// на всех страницах ЛК и админки — вместо самодельных «таблеток» (Z144, TG 6333: все элементы только из компонентов дизайн-системы).

import { ButtonGroup, ButtonGroupItem } from "@/components/base/button-group/button-group";

const ITEM =
  "min-h-11 min-w-11 shrink-0 grow basis-auto justify-center px-2 tracking-tight not-last:pr-2 md:min-h-0 md:min-w-0 md:flex-none md:px-4 md:tracking-normal md:not-last:pr-[calc(calc(var(--spacing)*4)+1px)]";

export function FilterGroup<T extends string>({ label, items, value, onChange, className }: { label: string; items: readonly { id: T; label: string }[]; value: T; onChange: (v: T) => void; className?: string }) {
  return (
    <ButtonGroup
      aria-label={label}
      size="md"
      className={className ?? "w-full max-w-full overflow-x-auto md:w-fit min-[1024px]:overflow-visible"}
      selectionMode="single"
      disallowEmptySelection
      selectedKeys={[value]}
      onSelectionChange={(k) => {
        const next = [...k][0] as T | undefined;
        if (next !== undefined) onChange(next);
      }}
    >
      {items.map((i) => (
        <ButtonGroupItem key={i.id} id={i.id} className={ITEM}>{i.label}</ButtonGroupItem>
      ))}
    </ButtonGroup>
  );
}
