// Z3174 (задача плана Астры № 006, О1 Общие компоненты): К5 «Карточка» — components/lk/ui/Card.tsx.
// Файл назван .test.ts, а не .test.tsx из брифа: vitest.config.ts берёт только tests/unit/**/*.test.ts, .tsx-тест не запускался бы совсем.
// Что проверяем: единый вид (макет biblioteka-komponentov.md § К5: рамка 1 px border-secondary, радиус 16, тень, внутри 24 / на телефоне 16, промежуток 16),
// все отступы кратны 8, три состояния (обычная · раскрытая · выделенная), заголовок и действия не перекрываются (перенос, а не наложение),
// цель нажатия заголовка-кнопки ≥ 44, кнопка раскрытия реально зовёт onExpandedChange, действия не лежат внутри кнопки.
import * as React from "react";
import { readFileSync } from "node:fs";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

vi.stubGlobal("React", React);   // vitest собирает .tsx классическим JSX — React нужен глобально
vi.mock("react", async (orig) => ({ ...(await orig<typeof import("react")>()), useId: () => "card-body-test" }));   // ровный id и вызов Card как функции без отрисовки

import { Card, CARD_ROOT, CARD_SELECTED } from "@/components/lk/ui/Card";

const html = (props: Parameters<typeof Card>[0]) => renderToStaticMarkup(React.createElement(Card, props));
const SRC = readFileSync("components/lk/ui/Card.tsx", "utf8");

/** Обход дерева элементов (то, что вернул Card до отрисовки). */
function walk(node: unknown, visit: (el: { type: unknown; props: Record<string, unknown> }) => void): void {
  if (Array.isArray(node)) return node.forEach((n) => walk(n, visit));
  if (!node || typeof node !== "object" || !("props" in node)) return;
  const el = node as { type: unknown; props: Record<string, unknown> };
  visit(el);
  walk(el.props.children, visit);
}

describe("К5 Карточка — единый вид (макет: 24/16, радиус 16, рамка, тень)", () => {
  it("корень: фон bg-primary, рамка 1 px border-secondary, радиус 16, тень 1, колонкой с промежутком 16", () => {
    for (const c of ["bg-primary", "border", "border-secondary", "rounded-2xl", "flex-col", "gap-4", "shadow-[0_1px_2px_rgb(16_24_40/0.05)]"]) expect(CARD_ROOT.split(" "), c).toContain(c);
  });

  it("внутри 24 на любой ширине (p-6, как в макетах M2/M4/M9d на 375 и 1600): другого отступа по ширине нет, и он не меньше 16", () => {
    const cls = CARD_ROOT.split(" ");
    expect(cls).toContain("p-6");
    const pads = cls.filter((c) => /^(\w+:)?p[xytblr]?-\d+$/.test(c));
    expect(pads).toEqual(["p-6"]);
    expect(pads.every((c) => Number(c.replace(/\D/g, "")) * 4 >= 16)).toBe(true);
  });

  it("старый вид (внутри 20, промежуток 14 / 12) не вернулся: p-5, gap-3, gap-3.5 в компоненте нет", () => {
    expect(SRC).not.toMatch(/\b(sm:)?p-5\b|\bgap-3(\.5)?\b|\bp-\[(20|14)px\]|\bgap-\[(12|14)px\]/);
  });

  it("все отступы и промежутки в файле кратны 8 (p-, px-, py-, gap-, gap-x-, gap-y-; шаг Tailwind = 4 px)", () => {
    const used = [...SRC.matchAll(/\b(?:sm:|md:)?(?:p|px|py|pt|pb|pl|pr|gap|gap-x|gap-y)-(\d+)\b/g)].map((m) => Number(m[1]) * 4);
    expect(used.length).toBeGreaterThan(4);
    expect(used.filter((px) => px % 8 !== 0), "отступы не кратны 8").toEqual([]);
  });

  it("корень без явного размера: не вылезает за колонку (min-w-0) и принимает свой className", () => {
    expect(CARD_ROOT.split(" ")).toContain("min-w-0");
    expect(html({ className: "col-span-2" })).toContain("col-span-2");
  });
});

describe("К5 Карточка — состояния", () => {
  it("обычная: шапка с заголовком, тело видно, кнопки раскрытия и выделения нет", () => {
    const h = html({ title: "Пакет", children: "тело" });
    expect(h).toMatch(/<h2[^>]*>Пакет<\/h2>/);
    expect(h).not.toContain("aria-expanded");
    expect(h).not.toContain("<button");
    expect(h).not.toContain("data-selected");
    expect(h).not.toContain(CARD_SELECTED);
    expect(h).not.toMatch(/data-card-body[^>]*hidden|hidden[^>]*data-card-body/);
    expect(h).toContain("тело");
  });

  it("раскрытая: кнопка-заголовок с aria-expanded=true и aria-controls на тело; тело видно", () => {
    const h = html({ title: "Счета", expandable: true, expanded: true, children: "строки" });
    expect(h).toMatch(/<button[^>]*aria-expanded="true"[^>]*aria-controls="card-body-test"/);
    expect(h).toContain('id="card-body-test"');
    expect(h).not.toMatch(/<div[^>]*id="card-body-test"[^>]*hidden/);
  });

  it("свёрнутая: aria-expanded=false, тело спрятано (hidden), но остаётся в разметке по id", () => {
    const h = html({ title: "Счета", expandable: true, expanded: false, children: "строки" });
    expect(h).toMatch(/aria-expanded="false"/);
    expect(h).toMatch(/<div[^>]*id="card-body-test"[^>]*hidden/);
  });

  it("выделенная: кольцо 2 px цветом кнопки кабинета и признак data-selected; не выделенная — без них", () => {
    expect(CARD_SELECTED).toBe("ring-2 ring-[color:var(--color-bg-brand-solid)]");
    // токен кольца обязан существовать: без него кольцо рисуется тёмным по умолчанию (так было в первой версии — токена lk-accent в проекте нет)
    const token = /var\((--[\w-]+)\)/.exec(CARD_SELECTED)?.[1] ?? "";
    expect(readFileSync("styles/brand.css", "utf8")).toContain(`${token}:`);
    const on = html({ title: "Партнёр", selected: true });
    expect(on).toContain('data-selected="true"');
    expect(on).toContain("ring-2");
    expect(html({ title: "Партнёр" })).not.toContain("ring-2");
  });

  it("кнопка раскрытия зовёт onExpandedChange: из свёрнутой — true, из раскрытой — false", () => {
    for (const [expanded, want] of [[false, true], [true, false]] as const) {
      const calls: boolean[] = [];
      const tree = Card({ title: "Счета", expandable: true, expanded, onExpandedChange: (v) => calls.push(v) });
      let clicked = 0;
      walk(tree, (el) => { if (el.type === "button" && typeof el.props.onClick === "function") { (el.props.onClick as () => void)(); clicked++; } });
      expect(clicked).toBe(1);
      expect(calls).toEqual([want]);
    }
  });

  it("раскрытие без обработчика не падает по клику (карточка ничего не делает сама)", () => {
    const tree = Card({ title: "Счета", expandable: true });
    walk(tree, (el) => { if (el.type === "button") expect(() => (el.props.onClick as () => void)()).not.toThrow(); });
  });
});

describe("К5 Карточка — заголовок и действия не перекрываются", () => {
  const h = html({ title: "Очень длинное название карточки партнёра на узком экране", actions: React.createElement("button", { type: "button" }, "Изменить"), hint: "Подпись", children: "тело" });

  it("шапка — ряд с переносом (flex-wrap) и промежутками 16 / 8: действия уходят строкой ниже, а не под заголовок", () => {
    const head = /<div class="([^"]*)" data-card-head/.exec(h)?.[1] ?? "";
    for (const c of ["flex", "flex-wrap", "min-w-0", "justify-between", "gap-x-4", "gap-y-2"]) expect(head.split(" "), c).toContain(c);
  });

  it("заголовок имеет базу 9rem (иначе на 375 схлопывается в столбик букв), сжимается и переносит слова (min-w-0, break-words), действия не сжимаются (flex-none) и сами переносятся", () => {
    const title = /<h2 class="([^"]*)"/.exec(h)?.[1] ?? "";
    for (const c of ["min-w-0", "flex-[1_1_9rem]", "break-words"]) expect(title.split(" "), c).toContain(c);
    const actions = /<div class="([^"]*)" data-card-actions/.exec(h)?.[1] ?? "";
    for (const c of ["flex-none", "flex-wrap", "gap-2"]) expect(actions.split(" "), c).toContain(c);
  });

  it("у раскрывающейся карточки заголовок тоже с базой 9rem — на 375 не схлопывается в столбик", () => {
    const x = html({ title: "Договор и сканы", expandable: true, actions: React.createElement("button", { type: "button" }, "Загрузить скан") });
    expect((/<h2 class="([^"]*)"/.exec(x)?.[1] ?? "").split(" ")).toContain("flex-[1_1_9rem]");
  });

  it("порядок: заголовок целиком закрыт, и только потом действия; подпись и тело — после шапки", () => {
    const iH = h.indexOf("</h2>"), iA = h.indexOf("data-card-actions"), iHint = h.indexOf("data-card-hint"), iBody = h.indexOf("data-card-body");
    expect(iH).toBeGreaterThan(0);
    expect(iA).toBeGreaterThan(iH);
    expect(iHint).toBeGreaterThan(iA);
    expect(iBody).toBeGreaterThan(iHint);
  });

  it("действия — сосед заголовка, а не внутри раскрывающей кнопки: вложенных нажимаемых элементов нет", () => {
    const x = html({ title: "Счета", expandable: true, expanded: true, actions: React.createElement("button", { type: "button" }, "Выставить счёт") });
    const btn = /<button[^>]*aria-expanded[\s\S]*?<\/button>/.exec(x)?.[0] ?? "";
    expect(btn).toContain("Счета");
    expect(btn).not.toContain("Выставить счёт");
    expect(btn.match(/<button/g)?.length).toBe(1);
    expect(x.indexOf("Выставить счёт")).toBeGreaterThan(x.indexOf("</h2>"));
  });

  it("цель нажатия заголовка-кнопки не меньше 44 (min-h-11) и на всю ширину шапки; значок-стрелка скрыт от чтения", () => {
    const x = html({ title: "Счета", expandable: true });
    const cls = /<button[^>]*class="([^"]*)"/.exec(x)?.[1] ?? "";
    expect(cls.split(" ")).toContain("min-h-11");
    expect(cls.split(" ")).toContain("w-full");
    expect(x).toMatch(/<span aria-hidden="true"[^>]*>▾<\/span>/);
  });

  it("у кнопки раскрытия видимое кольцо фокуса 2 px", () => {
    const cls = /<button[^>]*class="([^"]*)"/.exec(html({ title: "Счета", expandable: true }))?.[1] ?? "";
    expect(cls).toContain("focus-visible:outline-2");
    expect(cls).toContain("outline-focus-ring");
  });
});

describe("К5 Карточка — разметка и крайние случаи", () => {
  it("уровень заголовка: по умолчанию h2; headingLevel 3 и 4 — h3 и h4", () => {
    expect(html({ title: "А" })).toMatch(/<h2/);
    expect(html({ title: "А", headingLevel: 3 })).toMatch(/<h3/);
    expect(html({ title: "А", headingLevel: 4 })).toMatch(/<h4/);
  });

  it("корень — section по умолчанию, div и li по просьбе (карточки в списке)", () => {
    expect(html({ title: "А" })).toMatch(/^<section /);
    expect(html({ title: "А", as: "div" })).toMatch(/^<div /);
    expect(html({ title: "А", as: "li" })).toMatch(/^<li /);
  });

  it("без заголовка и без действий шапки нет; с одними действиями шапка есть", () => {
    const a = html({ children: "только тело" });
    expect(a).not.toContain("data-card-head");
    expect(a).not.toMatch(/<h[234]/);
    expect(html({ actions: React.createElement("span", null, "x") })).toContain("data-card-head");
  });

  it("раскрытие без заголовка не рисует кнопку (нечего нажимать)", () => {
    expect(html({ expandable: true, children: "тело" })).not.toContain("<button");
  });

  it("подпись — под шапкой, мелким текстом; без hint абзаца нет", () => {
    expect(html({ title: "А", hint: "пояснение" })).toMatch(/<p class="[^"]*text-sm[^"]*" data-card-hint="">пояснение<\/p>/);
    expect(html({ title: "А" })).not.toContain("data-card-hint");
  });

  it("тело — колонка с промежутком 16, как и корень", () => {
    expect(html({ title: "А", children: "x" })).toMatch(/<div[^>]*class="[^"]*flex-col[^"]*gap-4[^"]*"[^>]*data-card-body|<div id="[^"]*" class="[^"]*gap-4[^"]*" data-card-body/);
  });
});
