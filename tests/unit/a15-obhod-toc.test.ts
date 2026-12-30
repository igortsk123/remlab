import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Z177-q3 (обход d1): оглавление «Инструкции для программиста» — пункты-ссылки на разделы страницы; подсветка текущего раздела ставится в браузере
// (`aria-current="location"` по прокрутке), в разметке с сервера её нет — тогда страница и ссылки те же, что были.
(globalThis as { React?: unknown }).React = React;   // vitest собирает .tsx классическим JSX
const { ApiDocs } = await import("@/components/partner-docs/ApiDocs");
const { TocLinks } = await import("@/components/partner-docs/TocLinks");
const html = renderToStaticMarkup(createElement(ApiDocs));
const hrefs = [...html.matchAll(/<a [^>]*href="#([^"]+)"/g)].map((m) => m[1]!);

describe("оглавление /partner/api", () => {
  it("каждая ссылка оглавления ведёт на раздел, который есть на странице", () => {
    expect(hrefs.length).toBeGreaterThan(10);
    for (const id of new Set(hrefs)) expect(html, id).toContain(`id="${id}"`);
  });

  it("оглавление выведено дважды (список на телефоне и колонка на ПК) — одни и те же пункты", () => {
    expect(hrefs.length % 2).toBe(0);
    const half = hrefs.length / 2;
    expect(hrefs.slice(0, half)).toEqual(hrefs.slice(half));
  });

  it("с сервера ни один пункт не подсвечен; ссылки в тексте и цели 44 px (телефон) не изменились", () => {
    expect(html).not.toContain('aria-current="location"');
    expect(html).toContain("min-h-11");
    expect(html).toContain("lg:min-h-9");
  });

  it("пункт в две строки получает вертикальный отступ — промежутки у всех пунктов одинаковые", () => {
    const one = renderToStaticMarkup(createElement(TocLinks, { items: [{ id: "a", label: "Раздел" }] }));
    expect(one).toContain("py-2");
    expect(one).toContain('href="#a"');
    expect(one).toContain("aria-[current=location]:bg-secondary");
  });
});
