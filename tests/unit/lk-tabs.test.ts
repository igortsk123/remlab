import React, { createElement } from "react";
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import {
  KEYBOARD_ACTIVATION, LABEL_CLASS, STORAGE_VERSION, Tabs, firstEnabledId, nextTabId, readActive, restoreActive, storageKey, writeActive, type LkTabItem, type TabsProps, type TabsStorage,
} from "@/components/lk/ui/Tabs";

// Z3177 (план Астры, 010, К9 «Вкладки», О1): стрелки и Tab работают, активная вкладка восстановлена; длинная подпись обрезается.
// Без браузера: логика — чистые функции (`nextTabId`, `restoreActive`, хранение), разметка — `renderToStaticMarkup`.
// Файл — `.test.ts`, а не `.test.tsx`, как в плане: `vitest.config.ts` запускает только `tests/unit/**/*.test.ts` (окружение node), `.tsx` не запустился бы никогда.

// Проводка самого компонента (круг 2, CR r5): `Tabs(props)` вызывается как обычная функция, а `useState`/`useEffect` подменены записывающими.
// Пока `hooks.fake` выключен, обе подмены отдают настоящие хуки React — тесты разметки выше идут на настоящем React без изменений.
const hooks = vi.hoisted(() => {
  const h = {
    fake: false,
    /** Значение, которое «вернёт» useState на этом проходе; `undefined` — начальное. */
    state: undefined as unknown,
    initial: undefined as unknown,
    setCalls: [] as unknown[],
    effects: [] as Array<() => void>,
    /** Зависимости каждого useEffect этого прохода (`undefined` — эффект без списка). */
    deps: [] as Array<unknown[] | undefined>,
    useState(init: unknown): [unknown, (v: unknown) => void] {
      h.initial = typeof init === "function" ? (init as () => unknown)() : init;
      return [h.state === undefined ? h.initial : h.state, (v) => void h.setCalls.push(v)];
    },
    useEffect(fn: () => void, deps?: unknown[]): void {
      h.effects.push(fn);
      h.deps.push(deps);
    },
  };
  return h;
});
vi.mock("react", async (importOriginal) => {
  const actual = await importOriginal<typeof import("react")>();
  return {
    ...actual,
    useState: (init: unknown) => (hooks.fake ? hooks.useState(init) : (actual.useState as (i: unknown) => unknown)(init)),
    useEffect: (fn: () => void, deps?: unknown[]) => (hooks.fake ? hooks.useEffect(fn, deps) : (actual.useEffect as (f: () => void, d?: unknown[]) => void)(fn, deps)),
  };
});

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

type BaseProps = { selectedKey?: string; keyboardActivation?: string; onSelectionChange: (k: string | number) => void };
/** Один проход `Tabs` как функции: что получил боевой BaseTabs, что записал setInner и какие эффекты встали в очередь. */
function prohod(p: Partial<TabsProps> = {}, state?: unknown) {
  hooks.fake = true;
  hooks.state = state;
  hooks.setCalls = [];
  hooks.effects = [];
  hooks.deps = [];
  try {
    const el = Tabs({ id: "t", items: ITEMS, ...p }) as ReactElement<BaseProps>;
    return { base: el.props, setCalls: hooks.setCalls, effects: hooks.effects, deps: hooks.deps, initial: hooks.initial };
  } finally {
    hooks.fake = false;
  }
}

describe("К9 вкладки: проводка компонента (что уходит в боевые вкладки, что пишется в хранилище)", () => {
  afterEach(() => {
    hooks.fake = false;
    hooks.state = undefined;
  });

  it("в боевые вкладки уходит автоматическая активация (стрелки переключают сразу) и активная вкладка из состояния", () => {
    const a = prohod({ storage: null });
    expect(a.base.keyboardActivation).toBe("automatic");
    expect(a.base.selectedKey).toBe("har");
    expect(a.initial).toBe("har");
    expect(prohod({ storage: null }, "nal").base.selectedKey).toBe("nal");
    expect(typeof a.base.onSelectionChange).toBe("function");
  });

  it("после перезагрузки сохранённая вкладка подставляется: эффект читает хранилище по ключу набора и кладёт её в состояние", () => {
    const st = fakeStorage({ [storageKey("t")]: "nal" });
    const a = prohod({ storage: st });
    expect(a.initial).toBe("har");
    expect(a.effects).toHaveLength(1);
    a.effects[0]!();
    expect(a.setCalls).toEqual(["nal"]);
  });

  it("сохранённой вкладки нет среди доступных или хранилище сломано — эффект ставит первую доступную, не пустоту", () => {
    for (const st of [fakeStorage({ [storageKey("t")]: "udalennaya" }), fakeStorage({ [storageKey("t")]: "sti" }), fakeStorage(), { getItem: () => { throw new Error("denied"); }, setItem: () => undefined } as TabsStorage]) {
      const a = prohod({ storage: st });
      a.effects[0]!();
      expect(a.setCalls).toEqual(["har"]);
    }
  });

  it("чужой набор не читается: у набора «t» и «u» свои ключи", () => {
    const st = fakeStorage({ [storageKey("u")]: "nal" });
    const a = prohod({ storage: st });
    a.effects[0]!();
    expect(a.setCalls).toEqual(["har"]);
  });

  it("выбор вкладки: запоминается в хранилище под ключом набора, ложится в состояние и доходит до onChange", () => {
    const st = fakeStorage();
    const seen: string[] = [];
    const a = prohod({ storage: st, onChange: (id) => seen.push(id) });
    a.base.onSelectionChange("put");
    expect(st.data).toEqual({ [storageKey("t")]: "put" });
    expect(a.setCalls).toEqual(["put"]);
    expect(seen).toEqual(["put"]);
  });

  it("недоступная или неизвестная вкладка не выбирается: ни состояния, ни записи, ни onChange", () => {
    const st = fakeStorage();
    const seen: string[] = [];
    const a = prohod({ storage: st, onChange: (id) => seen.push(id) });
    a.base.onSelectionChange("sti");
    a.base.onSelectionChange("net-takoj");
    expect(st.data).toEqual({});
    expect(a.setCalls).toEqual([]);
    expect(seen).toEqual([]);
  });

  it("управляемый режим (selectedId): активна переданная, эффект не читает хранилище, выбор не пишется и не меняет состояние, но onChange идёт", () => {
    const st = fakeStorage({ [storageKey("t")]: "nal" });
    const seen: string[] = [];
    const a = prohod({ storage: st, selectedId: "put", onChange: (id) => seen.push(id) });
    expect(a.base.selectedKey).toBe("put");
    a.effects[0]!();
    expect(a.setCalls).toEqual([]);
    a.base.onSelectionChange("nal");
    expect(a.setCalls).toEqual([]);
    expect(st.data).toEqual({ [storageKey("t")]: "nal" });
    expect(seen).toEqual(["nal"]);
  });

  it("без onChange выбор не падает; сбой записи в хранилище не мешает выбору", () => {
    const broken: TabsStorage = { getItem: () => null, setItem: () => { throw new Error("quota"); } };
    const a = prohod({ storage: broken });
    expect(() => a.base.onSelectionChange("put")).not.toThrow();
    expect(a.setCalls).toEqual(["put"]);
  });

  // Z3895 (доделка Z3177, выжили B6 и B7): раньше во всех проходах id набора был «t», и запись/чтение под жёстким ключом «t» тесты не отличали.
  it("набор с другим id (m4-tovar, не «t»): выбор пишется под ключом ИМЕННО этого набора", () => {
    const st = fakeStorage();
    const a = prohod({ id: "m4-tovar", storage: st });
    a.base.onSelectionChange("put");
    expect(storageKey("m4-tovar")).not.toBe(storageKey("t"));
    expect(st.data).toEqual({ "lk-tabs:v1:m4-tovar": "put" });
    expect(Object.keys(st.data)).toEqual([storageKey("m4-tovar")]);
    expect(a.setCalls).toEqual(["put"]);
  });

  it("набор с другим id: эффект читает ключ этого набора — не «t» и не чужой", () => {
    const svoj = fakeStorage({ [storageKey("m4-tovar")]: "nal", [storageKey("t")]: "put" });
    const a = prohod({ id: "m4-tovar", storage: svoj });
    a.effects[0]!();
    expect(a.setCalls).toEqual(["nal"]);
    // сохранено только под «t» — у набора m4-tovar ничего нет, значит первая доступная
    const chuzhoj = fakeStorage({ [storageKey("t")]: "put" });
    const b = prohod({ id: "m4-tovar", storage: chuzhoj });
    b.effects[0]!();
    expect(b.setCalls).toEqual(["har"]);
  });

  it("записал выбором — прочитал после перезагрузки: у набора m4-tovar и у m9b-staff вкладки не мешают друг другу", () => {
    const st = fakeStorage();
    prohod({ id: "m4-tovar", storage: st }).base.onSelectionChange("nal");
    prohod({ id: "m9b-staff", storage: st }).base.onSelectionChange("put");
    expect(st.data).toEqual({ "lk-tabs:v1:m4-tovar": "nal", "lk-tabs:v1:m9b-staff": "put" });
    const a = prohod({ id: "m4-tovar", storage: st });
    a.effects[0]!();
    expect(a.setCalls).toEqual(["nal"]);
    const b = prohod({ id: "m9b-staff", storage: st });
    b.effects[0]!();
    expect(b.setCalls).toEqual(["put"]);
  });

  // B7: зависимости эффекта. Проверяем СПИСОК зависимостей, который компонент передал в useEffect (подмена его записывает). Сам браузерный сценарий
  // «сменили набор — прочиталось новое сохранённое» здесь не проверен: e2e вкладок (Playwright) в проекте нет — см. отчёт, «не закрыто».
  it("зависимости эффекта: id набора, режим (управляемый или нет) и состав вкладок с пометкой недоступных", () => {
    const a = prohod({ id: "m4-tovar", storage: null });
    expect(a.deps).toEqual([["m4-tovar", false, "har|put|sti!|nal"]]);
    const c = prohod({ id: "m4-tovar", storage: null, selectedId: "put" });
    expect(c.deps).toEqual([["m4-tovar", true, "har|put|sti!|nal"]]);
  });

  it("зависимости меняются вместе с набором: другой id, другой состав или «недоступна» вместо «доступна» — другой список (эффект прочитает заново)", () => {
    const base = prohod({ id: "t", storage: null }).deps[0]!;
    expect(prohod({ id: "u", storage: null }).deps[0]).not.toEqual(base);
    expect(prohod({ id: "t", storage: null, items: ITEMS.slice(0, 2) }).deps[0]).not.toEqual(base);
    expect(prohod({ id: "t", storage: null, items: ITEMS.map((i) => (i.id === "sti" ? { ...i, disabled: false } : i)) }).deps[0]).not.toEqual(base);
    // одинаковый набор в новом массиве — те же зависимости: эффект не перечитывает хранилище на каждую отрисовку
    expect(prohod({ id: "t", storage: null, items: ITEMS.map((i) => ({ ...i })) }).deps[0]).toEqual(base);
  });
});
