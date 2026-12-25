import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { limitNumbers } from "@/lib/lk/limit-view";

// vitest собирает JSX по-старому (React в области видимости): кладём его до загрузки экрана.
(globalThis as { React?: unknown }).React = React;
const { Bar, Summary } = await import("@/components/lk/LimitView");

// Две главные цифры «Лимита» (вердикт d1, правка 3; a1 25.12): крупно — ОСТАЛОСЬ, полоса — доля ОСТАТКА, под ней — «потрачено».
const html = (remaining: number, size: number, state: "active" | "low" | "exhausted" = "active") =>
  renderToStaticMarkup(createElement(Summary, { state, remaining, size }));

describe("«Лимит»: две главные цифры", () => {
  it("чистая функция: 7 из 10 → крупно 7, из 10, потрачено 3, полоса 70 %", () => {
    expect(limitNumbers(7, 10)).toEqual({ big: 7, of: 10, spent: 3, barPercent: 70 });
    expect(limitNumbers(1, 10)).toEqual({ big: 1, of: 10, spent: 9, barPercent: 10 });
    expect(limitNumbers(0, 10)).toEqual({ big: 0, of: 10, spent: 10, barPercent: 0 });
  });
  it("разметка 7 из 10: крупное «7» (не 3 и не 10), «осталось из 10», «потрачено 3», полоса залита на 70 %", () => {
    const h = html(7, 10);
    expect(h).toMatch(/text-display-xs[^>]*>7<\/span>/);
    expect(h).toContain("осталось из 10");
    expect(h).toContain("потрачено 3");
    expect(h).toContain("width:70%");
    expect(h).toContain('aria-valuenow="70"');
  });
  it("разметка 1 из 10 («Мало»): крупно 1, потрачено 9, полоса 10 %", () => {
    const h = html(1, 10, "low");
    expect(h).toMatch(/text-display-xs[^>]*>1<\/span>/);
    expect(h).toContain("потрачено 9");
    expect(h).toContain("width:10%");
  });
  it("разметка 0 из 10: крупно 0, потрачено 10, полоса пустая (0 %)", () => {
    const h = html(0, 10, "exhausted");
    expect(h).toMatch(/text-display-xs[^>]*>0<\/span>/);
    expect(h).toContain("потрачено 10");
    expect(h).toContain("width:0%");
  });
  it("полоса отдельно: цвет по состоянию, ширина — остаток", () => {
    const low = renderToStaticMarkup(createElement(Bar, { state: "low", remaining: 3, size: 20 }));
    expect(low).toContain("width:15%");
    expect(low).toContain("color-bg-warning-solid");
    expect(renderToStaticMarkup(createElement(Bar, { state: "exhausted", remaining: 0, size: 20 }))).toContain("bg-error-solid");
  });
});
