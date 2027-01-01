import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import {
  KEYBOARD_ACTIVATION, LABEL_CLASS, STORAGE_VERSION, Tabs, firstEnabledId, nextTabId, readActive, restoreActive, storageKey, writeActive, type LkTabItem, type TabsProps, type TabsStorage,
} from "@/components/lk/ui/Tabs";

// Z3177 (план Астры, 010, К9 «Вкладки», О1): стрелки и Tab работают, активная вкладка восстановлена; длинная подпись обрезается.
// Без браузера: логика — чистые функции (`nextTabId`, `restoreActive`, хранение), разметка — `renderToStaticMarkup`.
// Файл — `.test.ts`, а не `.test.tsx`, как в плане: `vitest.config.ts` запускает только `tests/unit/**/*.test.ts` (окружение node), `.tsx` не запустился бы никогда.

// Боевой `components/application/tabs/tabs.tsx` не импортирует React, а vitest собирает JSX по-старому (`React.createElement`): даём ему React глобально, чужой файл не правим.
(globalThis as { React?: unknown }).React = React;

const ITEMS: LkTabItem[] = [
  { id: "har", label: "Характеристики" },
  { id: "put", label: "Путь в 3D" },
  { id: "sti", label: "Стили", disabled: true },
  { id: "nal", label: "Наличие", badge: 4 },
];
const html = (p: Partial<TabsProps> = {}) => renderToStaticMarkup(createElement(Tabs, { id: "t", items: ITEMS, storage: null, ...p }));
/** Открывающие теги всех вкладок (role="tab") по порядку. */
const tabTags = (m: string): string[] => m.match(/<div[^>]*role="tab"[^>]*>/g) ?? [];
const attr = (tag: string, name: string): string | null => new RegExp(`\\s${name}="([^"]*)"`).exec(tag)?.[1] ?? null;
const fakeStorage = (init: Record<string, string> = {}): TabsStorage & { data: Record<string, string> } => {
  const data = { ...init };
  return { data, getItem: (k) => (k in data ? data[k]! : null), setItem: (k, v) => void (data[k] = v) };
};

describe("К9 вкладки: стрелки", () => {
  it("→ и ← листают по доступным вкладкам, недоступная «Стили» пропускается", () => {
    expect(nextTabId(ITEMS, "har", "ArrowRight")).toBe("put");
    expect(nextTabId(ITEMS, "put", "ArrowRight")).toBe("nal");
    expect(nextTabId(ITEMS, "nal", "ArrowLeft")).toBe("put");
  });

  it("на краю — по кругу: с последней → на первую, с первой ← на последнюю", () => {
    expect(nextTabId(ITEMS, "nal", "ArrowRight")).toBe("har");
    expect(nextTabId(ITEMS, "har", "ArrowLeft")).toBe("nal");
  });

  it("стрелки переключают вкладку сразу (автоматическая активация), а не только двигают фокус", () => {
    expect(KEYBOARD_ACTIVATION).toBe("automatic");
  });

  it("Home — первая доступная, End — последняя доступная", () => {
    expect(nextTabId(ITEMS, "put", "Home")).toBe("har");
    expect(nextTabId(ITEMS, "har", "End")).toBe("nal");
    const first_disabled: LkTabItem[] = [{ id: "a", label: "А", disabled: true }, { id: "b", label: "Б" }, { id: "c", label: "В", disabled: true }];
    expect(nextTabId(first_disabled, "b", "Home")).toBe("b");
    expect(nextTabId(first_disabled, "b", "End")).toBe("b");
  });

  it("текущая вкладка неизвестна или недоступна — → берёт первую, ← последнюю; доступных нет — null", () => {
    expect(nextTabId(ITEMS, "sti", "ArrowRight")).toBe("har");
    expect(nextTabId(ITEMS, "net-takoj", "ArrowLeft")).toBe("nal");
    expect(nextTabId(ITEMS, null, "ArrowRight")).toBe("har");
    expect(nextTabId([{ id: "x", label: "Х", disabled: true }], "x", "ArrowRight")).toBeNull();
    expect(nextTabId([], null, "Home")).toBeNull();
  });

  it("одна доступная вкладка — стрелки остаются на ней", () => {
    const one: LkTabItem[] = [{ id: "a", label: "А" }];
    expect(nextTabId(one, "a", "ArrowRight")).toBe("a");
    expect(nextTabId(one, "a", "ArrowLeft")).toBe("a");
  });
});

describe("К9 вкладки: активная вкладка восстанавливается", () => {
  it("сохранённая вкладка есть среди доступных — она и активна", () => {
    expect(restoreActive(ITEMS, "nal")).toBe("nal");
  });

  it("сохранённой нет, она пропала из набора или стала недоступной — молча первая доступная, не пустота", () => {
    expect(restoreActive(ITEMS, null)).toBe("har");
    expect(restoreActive(ITEMS, undefined)).toBe("har");
    expect(restoreActive(ITEMS, "udalennaya")).toBe("har");
    expect(restoreActive(ITEMS, "sti")).toBe("har");
    expect(firstEnabledId([{ id: "x", label: "Х", disabled: true }])).toBeNull();
  });

  it("ключ хранения — свой у каждого набора и с номером версии формата", () => {
    expect(STORAGE_VERSION).toBe("v1");
    expect(storageKey("m4-tovar")).toBe("lk-tabs:v1:m4-tovar");
    expect(storageKey("m4-tovar")).not.toBe(storageKey("m9b-staff"));
  });

  it("записал → прочитал: вкладка возвращается; в чужой набор не попадает", () => {
    const st = fakeStorage();
    expect(writeActive(st, "m4-tovar", "put")).toBe(true);
    expect(readActive(st, "m4-tovar")).toBe("put");
    expect(readActive(st, "m9b-staff")).toBeNull();
    expect(st.data).toEqual({ "lk-tabs:v1:m4-tovar": "put" });
  });

  it("хранилище сломано или закрыто — экран не падает: читается «ничего», запись возвращает false", () => {
    const broken: TabsStorage = { getItem: () => { throw new Error("denied"); }, setItem: () => { throw new Error("quota"); } };
    expect(readActive(broken, "t")).toBeNull();
    expect(writeActive(broken, "t", "har")).toBe(false);
    expect(readActive(null, "t")).toBeNull();
    expect(writeActive(undefined, "t", "har")).toBe(false);
  });
});

describe("К9 вкладки: разметка", () => {
  it("роли и обход: один tablist, вкладки с role=tab, панель с role=tabpanel", () => {
    const m = html();
    expect((m.match(/role="tablist"/g) ?? []).length).toBe(1);
    expect(tabTags(m)).toHaveLength(4);
    expect(m).toContain('role="tabpanel"');
  });

  it("активна одна — первая доступная; вкладки не лезут в обход Tab (tabindex только -1 или нет), а панель в обходе (tabindex 0): Tab уходит из списка в панель", () => {
    const m = html();
    const tags = tabTags(m);
    expect(tags.map((t) => attr(t, "aria-selected"))).toEqual(["true", "false", "false", "false"]);
    for (const t of tags) expect(["-1", null]).toContain(attr(t, "tabindex"));
    expect(/<div[^>]*role="tabpanel"[^>]*>/.exec(m)?.[0]).toMatch(/tabindex="0"/);
  });

  it("управляемая вкладка: selectedId выбирает нужную, а неизвестная или недоступная — первую доступную", () => {
    expect(tabTags(html({ selectedId: "nal" })).map((t) => attr(t, "aria-selected"))).toEqual(["false", "false", "false", "true"]);
    expect(tabTags(html({ selectedId: "udalennaya" })).map((t) => attr(t, "aria-selected"))).toEqual(["true", "false", "false", "false"]);
    expect(tabTags(html({ selectedId: "sti" })).map((t) => attr(t, "aria-selected"))).toEqual(["true", "false", "false", "false"]);
  });

  it("недоступная вкладка помечена aria-disabled и не берёт фокус", () => {
    const sti = tabTags(html())[2]!;
    expect(attr(sti, "aria-disabled")).toBe("true");
    expect(attr(sti, "tabindex")).not.toBe("0");
  });

  it("панель только у активной вкладки: её содержимое есть в разметке, чужих панелей нет", () => {
    const m = html({ panels: { har: "ТЕКСТ-ХАРАКТЕРИСТИК", put: "ТЕКСТ-ПУТИ" } });
    expect(m).toContain("ТЕКСТ-ХАРАКТЕРИСТИК");
    expect(m).not.toContain("ТЕКСТ-ПУТИ");
    expect(html({ selectedId: "put", panels: { har: "ТЕКСТ-ХАРАКТЕРИСТИК", put: "ТЕКСТ-ПУТИ" } })).toContain("ТЕКСТ-ПУТИ");
  });

  it("длинная подпись: не переносится, обрезается «…», полный текст в title; цель нажатия ≥ 44 на телефоне", () => {
    const dlinnaya = "Очень длинное название вкладки, которое не помещается в одну строку на телефоне";
    const m = html({ items: [{ id: "a", label: dlinnaya }, { id: "b", label: "Коротко" }] });
    expect(LABEL_CLASS).toContain("truncate");
    expect(LABEL_CLASS).toContain("max-w-64");
    expect(m).toContain(`title="${dlinnaya}"`);
    expect(m).toContain("truncate");
    expect(m).toContain("whitespace-nowrap");
    expect(m).toContain("min-h-11");
  });

  it("плашка с числом рисуется у вкладки, где она задана", () => {
    expect(html()).toMatch(/>4</);
  });
});
