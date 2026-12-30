"use client";

// Оглавление «Инструкции для программиста» (Z177-q3, обход d1): пункты-ссылки и подсветка раздела, который читают сейчас. Страница в ~20 000 px,
// без подсветки не видно, где ты. Без скрипта (и до загрузки) — прежние ссылки без подсветки. Подсвеченный пункт помечен `aria-current="location"`.

import { useEffect, useState } from "react";

export type TocItem = { id: string; label: string };

export function TocLinks({ items }: { items: TocItem[] }) {
  const [cur, setCur] = useState<string | null>(null);
  const ids = items.map((t) => t.id).join("|");
  useEffect(() => {
    const list = ids.split("|");
    const els = list.map((id) => document.getElementById(id)).filter((e): e is HTMLElement => e !== null);
    if (els.length === 0 || typeof IntersectionObserver === "undefined") return;
    const seen = new Set<string>();
    // верхняя полоса окна (ниже шапки, до 40 % высоты): первый по порядку раздел, который в неё попал, — текущий
    const io = new IntersectionObserver(
      (entries) => {
        for (const e of entries) {
          if (e.isIntersecting) seen.add(e.target.id);
          else seen.delete(e.target.id);
        }
        const first = list.find((id) => seen.has(id));
        if (first) setCur(first);
      },
      { rootMargin: "-80px 0px -60% 0px" },
    );
    for (const e of els) io.observe(e);
    return () => io.disconnect();
  }, [ids]);
  return (
    <div className="flex flex-col gap-0.5">
      {items.map((t) => (
        <a
          key={t.id}
          href={`#${t.id}`}
          aria-current={cur === t.id ? "location" : undefined}
          className="flex min-h-11 items-center rounded-md px-3 py-2 text-sm font-medium text-tertiary hover:bg-secondary_hover hover:text-primary aria-[current=location]:bg-secondary aria-[current=location]:text-primary lg:min-h-9"
        >
          {t.label}
        </a>
      ))}
    </div>
  );
}
