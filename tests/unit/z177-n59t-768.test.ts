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
  it("4 плитки — как было (md), 3 — всегда три в ряд", () => {
    const c4 = classesOf(html(createElement(Stats, { items: mk(4) })));
    expect(c4).toContain("md:grid-cols-4");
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
