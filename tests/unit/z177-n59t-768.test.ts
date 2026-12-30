import { readFileSync } from "node:fs";
import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Z177-n59т: на 768 px (меню Админа слева, под содержимое ~408 px) плитки «Модель есть / Не нужна» обрезались, а ряд «В магазине | 3D-модель» вылезал вправо (вбок 57 px).
// Правило: 5 плиток — в один ряд только с xl, до того по 2; ряды кнопок переносятся (flex-wrap), а не вылезают.
(globalThis as { React?: unknown }).React = React;
const { Stats } = await import("@/components/admin/magaziny/bits");
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);
const src = (f: string) => readFileSync(path.join(process.cwd(), f), "utf8");
const mk = (n: number) => Array.from({ length: n }, (_, i) => ({ label: `П${i + 1}`, value: String(i * 1111) }));
const classesOf = (h: string): string => h.match(/class="([^"]*)"/g)?.join(" ") ?? "";

describe("Stats: плитки не обрезаются на 768", () => {
  it("5 плиток: ряд из 5 — с xl, а не с md", () => {
    const c = classesOf(html(createElement(Stats, { items: mk(5) })));
    expect(c).toContain("xl:grid-cols-5");
    expect(c).not.toContain("md:grid-cols-5");
    expect(c).toContain("xl:border-l");
    expect(c).not.toContain("md:border-l");
    expect(c).toContain("xl:col-span-1");
    expect(c).not.toContain("md:col-span-1");
  });
  it("4 плитки — в ряд с lg (Z177-q53: на 768 четвёртая упиралась в край), 3 — всегда три в ряд", () => {
    const c4 = classesOf(html(createElement(Stats, { items: mk(4) })));
    expect(c4).toContain("lg:grid-cols-4");
    expect(c4).not.toContain("md:grid-cols-4");
    expect(c4).not.toContain("xl:grid-cols");
    const c3 = classesOf(html(createElement(Stats, { items: mk(3) })));
    expect(c3).toContain("grid-cols-3");
    expect(c3).not.toContain("md:grid-cols");
  });
  it("все подписи и значения на месте при 3, 4 и 5 плитках", () => {
    for (const n of [3, 4, 5]) {
      const h = html(createElement(Stats, { items: mk(n) }));
      for (let i = 0; i < n; i++) expect(h).toContain(`П${i + 1}`);
    }
  });
});

describe("ряды кнопок переносятся, а не вылезают вправо", () => {
  it("карточка товара: «В магазине | 3D-модель»", () => {
    expect(src("components/admin/magaziny/ProductView.tsx")).toContain("sm:flex-row sm:flex-wrap");
  });
  it("панель проверки: кнопки владельца и подтверждение причины", () => {
    const s = src("components/admin/magaziny/ProverkaPanel.tsx");
    expect(s).toContain('sm:flex-row sm:flex-wrap [&>*]:min-h-11 [&>*]:sm:min-h-0" data-testid="knopki-vladelca"');
    expect(s).toContain('sm:flex-row sm:flex-wrap [&>*]:min-h-11 [&>*]:sm:min-h-0" data-testid="podtverzhdenie-knopki"');
  });
});

// Z177-q53 (замечания прохода s14, a14): слова вместо числа, фильтры одной ширины, фильтры журнала переносятся, цели масштаба ≥ 44 на телефоне, подсказка «таблицу можно листать».
describe("Z177-q53: правки по проходу s14", () => {
  it("«нет данных» вместо числа — обычным шрифтом; число — крупным", () => {
    const h = html(createElement(Stats, { items: [{ label: "В наличии", value: "нет данных" }, { label: "Товаров", value: "15 653" }, { label: "Минус", value: "−3" }] }));
    expect(h).toMatch(/<dd class="whitespace-nowrap text-sm font-semibold[^"]*">нет данных</);
    expect(h).toMatch(/<dd class="text-display-xs font-semibold[^"]*">15 653</);
    expect(h).toMatch(/<dd class="text-display-xs font-semibold[^"]*">−3</);
  });
  it("три фильтра магазина — одной ширины (md:w-52); над таблицей подсказка про листание, до lg", () => {
    const s = src("components/admin/magaziny/ProductsList.tsx");
    expect(s.match(/<div className="md:w-52"><NativeSelect selectClassName="pr-9 w-full min-w-0"/g)?.length).toBe(3);   // ширину держит сам select: w-full min-w-0 (иначе он шире обёртки, CR d1 19:39)
    expect(s).toContain('data-testid="tablica-listaetsya"');
    expect(s).toMatch(/text-tertiary lg:hidden" data-testid="tablica-listaetsya"/);
  });
  it("журнал просмотров: строка фильтров переносится, а не упирается в край", () => {
    expect(src("components/lk/JournalView.tsx")).toContain("md:flex-row md:flex-wrap md:items-center md:px-5 md:py-4");
  });
  it("масштаб экрана: кнопки − и + не меньше 44 px на телефоне", () => {
    expect(src("components/ZoomControl.tsx")).toContain("min-h-11 min-w-11");
    expect(src("components/ZoomControl.tsx")).toContain("min-[701px]:min-h-7 min-[701px]:min-w-7");   // граница та же, что у шапки сайта (701), не md 768
  });
  it("шапка сайта на телефоне: ряд «зум + Моя лаборатория» переносится под бренд, а не расширяет страницу (CR d1 19:39, +20 px вбок на 375)", () => {
    const css = src("app/globals.css");
    expect(css).toMatch(/\.site-header-top \{[^}]*flex-wrap: wrap/);
    expect(css).toMatch(/@media \(max-width: 700px\) \{ \.header-controls \{ margin-left: auto; \} \}/);
    expect(css).toMatch(/\.site-nav \{ margin-inline: -20px; padding-inline: 20px;/);   // полоса разделов листается до края экрана
  });
});
