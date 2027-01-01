"use client";

import type { ReactElement, ReactNode } from "react";
import React, { useEffect, useState } from "react";
import { Tab, TabList, TabPanel, Tabs as BaseTabs } from "@/components/application/tabs/tabs";

// К9 «Вкладки» общего набора кабинета (план Астры, задача 010, О1): одни вкладки на все экраны ЛК и Админа (M4 «Характеристики · Путь в 3D · Стили · Наличие» и др.).
// Тонкая обёртка над боевыми `components/application/tabs/tabs.tsx` (React Aria: роли tablist/tab/tabpanel, обход Tab, стрелки). Свои здесь — договорённости кабинета:
// • активная вкладка — одна, в обходе Tab только она (остальные — стрелками): Tab уходит из списка вкладок в панель, а не по кругу;
// • стрелки ←/→ переключают вкладку сразу (активация автоматическая), Home/End — первая и последняя, по кругу, недоступные пропускаются;
// • активная вкладка восстанавливается после перезагрузки: хранится в `localStorage` по ключу `lk-tabs:v1:<id>`; значение, которого нет среди вкладок
//   (убрали вкладку, сменили набор), молча сбрасывается на первую доступную — старое значение не «перекрывает» новый набор (урок sup2: версия ключа);
// • длинная подпись не переносится: обрезается с «…», полный текст — в `title`; цель нажатия ≥ 44 на телефоне даёт боевая вкладка (`CELI44_H`).

export type LkTabItem = { id: string; label: string; disabled?: boolean; badge?: number | string };

export type ArrowKey = "ArrowLeft" | "ArrowRight" | "Home" | "End";

/** Номер версии в ключе: сменился формат — старые значения не читаются. */
export const STORAGE_VERSION = "v1";
export const storageKey = (tabsId: string): string => `lk-tabs:${STORAGE_VERSION}:${tabsId}`;

/** Стрелки ←/→ переключают вкладку сразу, без Enter (у боевых вкладок по умолчанию «вручную»). */
export const KEYBOARD_ACTIVATION = "automatic" as const;

/** Подпись длиннее этой обрезается многоточием (ширина вкладки ≤ 16 rem = 256 px). */
export const LABEL_CLASS = "block max-w-64 truncate";

/** Что нужно от хранилища: подходит и `localStorage`, и подделка в тесте. */
export type TabsStorage = Pick<Storage, "getItem" | "setItem">;

const enabled = (items: readonly LkTabItem[]): LkTabItem[] => items.filter((i) => !i.disabled);

/** Первая доступная вкладка или `null`, если доступных нет. */
export function firstEnabledId(items: readonly LkTabItem[]): string | null {
    return enabled(items)[0]?.id ?? null;
}

/** Какая вкладка активна: сохранённая, если она есть среди доступных; иначе — первая доступная. Чистая функция, без хранилища и часов. */
export function restoreActive(items: readonly LkTabItem[], stored: string | null | undefined): string | null {
    if (stored != null && enabled(items).some((i) => i.id === stored)) return stored;
    return firstEnabledId(items);
}

/** Куда переходит активная вкладка по клавише; недоступные пропускаются, конец и начало замкнуты по кругу. Нет доступных — `null`. */
export function nextTabId(items: readonly LkTabItem[], current: string | null, key: ArrowKey): string | null {
    const list = enabled(items);
    if (list.length === 0) return null;
    if (key === "Home") return list[0]!.id;
    if (key === "End") return list[list.length - 1]!.id;
    const at = list.findIndex((i) => i.id === current);
    if (at < 0) return key === "ArrowRight" ? list[0]!.id : list[list.length - 1]!.id;
    const step = key === "ArrowRight" ? 1 : -1;
    return list[(at + step + list.length) % list.length]!.id;
}

/** Читает сохранённую вкладку; сбой хранилища (закрыто политикой браузера, нет места) — как «ничего не сохранено». */
export function readActive(storage: TabsStorage | null | undefined, tabsId: string): string | null {
    try {
        return storage?.getItem(storageKey(tabsId)) ?? null;
    } catch {
        return null;
    }
}

/** Запоминает вкладку; сбой хранилища не ломает экран. */
export function writeActive(storage: TabsStorage | null | undefined, tabsId: string, id: string): boolean {
    try {
        storage?.setItem(storageKey(tabsId), id);
        return storage != null;
    } catch {
        return false;
    }
}

export type TabsProps = {
    /** Имя набора вкладок на экране — часть ключа хранения, у каждого набора своё (`m4-tovar`, `m9b-staff` …). */
    id: string;
    items: readonly LkTabItem[];
    /** Содержимое панелей по `id` вкладки; у вкладки без записи панель пустая. */
    panels?: Readonly<Record<string, ReactNode>>;
    /** Задать активную вкладку снаружи (управляемый режим); без неё вкладка хранится внутри и восстанавливается. */
    selectedId?: string;
    onChange?: (id: string) => void;
    /** Подмена хранилища (тест); по умолчанию — `localStorage`, а на сервере — никакого. */
    storage?: TabsStorage | null;
    className?: string;
    "aria-label"?: string;
};

const browserStorage = (): TabsStorage | null => {
    try {
        return typeof window === "undefined" ? null : window.localStorage;
    } catch {
        return null;
    }
};

export function Tabs(p: TabsProps): ReactElement {
    const controlled = p.selectedId !== undefined;
    // Первая отрисовка (и сервер) — без чтения хранилища, чтобы разметка совпала при гидратации; сохранённая вкладка подставляется следом.
    const [inner, setInner] = useState<string | null>(() => restoreActive(p.items, null));
    const active = controlled ? restoreActive(p.items, p.selectedId) : restoreActive(p.items, inner);

    // Набор вкладок для зависимости эффекта: массив из пропсов каждый раз новый, а читать хранилище заново нужно, лишь когда сменился состав или id.
    const itemsKey = p.items.map((i) => (i.disabled ? `${i.id}!` : i.id)).join("|");

    useEffect(() => {
        if (controlled) return;
        const saved = restoreActive(p.items, readActive(p.storage === undefined ? browserStorage() : p.storage, p.id));
        setInner(saved);
        // eslint-disable-next-line react-hooks/exhaustive-deps -- состав задан `itemsKey`, хранилище — подмена для теста, на ходу не меняется
    }, [p.id, controlled, itemsKey]);

    const pick = (key: string | number): void => {
        const id = String(key);
        if (!enabled(p.items).some((i) => i.id === id)) return;
        if (!controlled) {
            setInner(id);
            writeActive(p.storage === undefined ? browserStorage() : p.storage, p.id, id);
        }
        p.onChange?.(id);
    };

    return (
        <BaseTabs selectedKey={active ?? undefined} onSelectionChange={pick} keyboardActivation={KEYBOARD_ACTIVATION} className={p.className}>
            <TabList type="underline" size="md" aria-label={p["aria-label"] ?? "Вкладки"}>
                {p.items.map((it) => (
                    <Tab key={it.id} id={it.id} isDisabled={it.disabled} badge={it.badge}>
                        <span className={LABEL_CLASS} title={it.label}>
                            {it.label}
                        </span>
                    </Tab>
                ))}
            </TabList>
            {p.items.map((it) => (
                <TabPanel key={it.id} id={it.id}>
                    {p.panels?.[it.id] ?? null}
                </TabPanel>
            ))}
        </BaseTabs>
    );
}
