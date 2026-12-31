// Z3173 (план Астры 005, К4): плитка с цифрой. Главное: ноль ≠ «данных нет», красным бывает только число больше нуля, длинное число не рвётся и не режется.
// Разметку смотрим через renderToStaticMarkup (как a15-obhod-toc): окружение vitest — node, без браузера. Как плитка ложится в 375/768/1600/1920 — кадрами (проверка К).

import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

(globalThis as { React?: unknown }).React = React; // vitest собирает .tsx классическим JSX (как a15-obhod-toc)
const { StatTile, formatTileNumber, hasNumber, tileState, valueSize } = await import("@/components/lk/ui/StatTile");

const NBSP = "\u00a0";
const html = (props: Parameters<typeof StatTile>[0]): string => renderToStaticMarkup(createElement(StatTile, props));
const stateOf = (h: string): string => /data-state="(\w+)"/.exec(h)?.[1] ?? "";
const valueOf = (h: string): string => /data-testid="lk-stat-value">(.*?)<\/dd>/.exec(h)?.[1] ?? "";
const valueClass = (h: string): string => /<dd class="([^"]*)" data-testid="lk-stat-value"/.exec(h)?.[1] ?? "";

describe("К4 StatTile: ноль и «данных нет» — разные вещи", () => {
  it("ноль рисуется цифрой 0, обычным цветом, без «нет данных»", () => {
    const h = html({ label: "Требуют внимания", value: 0, attention: true });
    expect(stateOf(h)).toBe("zero");
    expect(valueOf(h)).toBe("0");
    expect(h).not.toContain("нет данных");
    expect(h).not.toContain("text-error-primary");
    expect(h).not.toContain("требует внимания");
  });

  it("null, undefined, NaN и бесконечность — «данных нет»: тире и слова, цифры 0 нигде нет", () => {
    for (const v of [null, undefined, Number.NaN, Number.POSITIVE_INFINITY]) {
      const h = html({ label: "Товаров", value: v });
      expect(stateOf(h), String(v)).toBe("empty");
      expect(h, String(v)).toContain("—");
      expect(h, String(v)).toContain("нет данных");
      expect(valueOf(h), String(v)).not.toMatch(/\d/);
      expect(h, String(v)).not.toContain("text-error-primary");
    }
  });

  it("«нет данных» не краснеет, даже если включено внимание; свои слова вместо числа — emptyText", () => {
    const h = html({ label: "Товаров", value: null, attention: true, emptyText: "снимка нет" });
    expect(stateOf(h)).toBe("empty");
    expect(h).toContain("снимка нет");
    expect(h).not.toContain("нет данных");
    expect(h).not.toContain("text-error-primary");
  });

  it("пометка в состоянии «нет данных» не показывается — вместо неё слова про отсутствие данных", () => {
    const h = html({ label: "Товаров", value: null, note: "из них принято 12" });
    expect(h).not.toContain("из них принято 12");
  });
});

describe("К4 StatTile: число и внимание", () => {
  it("число — с разрядами через неразрывный пробел, цифры табличные, не переносится", () => {
    const h = html({ label: "Товаров", value: 23009 });
    expect(stateOf(h)).toBe("value");
    expect(valueOf(h)).toBe(`23${NBSP}009`);
    expect(valueClass(h)).toContain("tabular-nums");
    expect(valueClass(h)).toContain("whitespace-nowrap");
    expect(valueClass(h)).toContain("text-primary");
  });

  it("число больше нуля с attention — красным и с припиской для экранного чтения", () => {
    const h = html({ label: "Требуют внимания", value: 7, attention: true });
    expect(stateOf(h)).toBe("attention");
    expect(valueClass(h)).toContain("text-error-primary");
    expect(h).toContain('class="sr-only"');
    expect(h).toContain("требует внимания");
  });

  it("число без attention красным не бывает", () => {
    const h = html({ label: "Товаров", value: 7 });
    expect(stateOf(h)).toBe("value");
    expect(h).not.toContain("text-error-primary");
  });

  it("отрицательное число — обычное, не «внимание»", () => {
    expect(tileState(-3, true)).toBe("value");
  });

  it("пометка показывается под подписью; пустая строка — не рисуется", () => {
    expect(html({ label: "Товаров", value: 5, note: "из них принято 2" })).toContain('data-testid="lk-stat-note">из них принято 2<');
    expect(html({ label: "Товаров", value: 5, note: "" })).not.toContain("lk-stat-note");
  });

  it("подпись и число в разметке: подпись первой (экранное чтение), на глаз число выше (order)", () => {
    const h = html({ label: "Товаров", value: 5 });
    expect(h.indexOf("Товаров")).toBeLessThan(h.indexOf('data-testid="lk-stat-value"'));
    expect(h).toMatch(/order-2[^"]*">Товаров/);
    expect(valueClass(h)).toContain("order-1");
  });
});

describe("К4 StatTile: длинное число помещается", () => {
  it("размер цифры падает по длине записи (вместе с разрядными пробелами): 30 → 24 → 20 → 16 → 14 → 12", () => {
    expect(valueSize(formatTileNumber(23009))).toBe("text-display-sm"); // «23 009» — 6
    expect(valueSize(formatTileNumber(234567))).toBe("text-display-xs"); // «234 567» — 7
    expect(valueSize(formatTileNumber(1234567))).toBe("text-xl"); // «1 234 567» — 9
    expect(valueSize(formatTileNumber(12345678))).toBe("text-md"); // «12 345 678» — 10
    expect(valueSize(formatTileNumber(123456789))).toBe("text-md"); // «123 456 789» — 11
    expect(valueSize(formatTileNumber(12345678901))).toBe("text-sm"); // «12 345 678 901» — 14
    expect(valueSize(formatTileNumber(1234567890123))).toBe("text-xs"); // «1 234 567 890 123» — 17
  });

  it("чем длиннее запись, тем размер не больше (лестница не ломается)", () => {
    const PX: Record<string, number> = { "text-display-sm": 30, "text-display-xs": 24, "text-xl": 20, "text-md": 16, "text-sm": 14, "text-xs": 12 };
    let prev = 99;
    for (let len = 1; len <= 20; len++) {
      const px = PX[valueSize("1".repeat(len))];
      expect(px, `длина ${len}`).toBeDefined();
      expect(px!).toBeLessThanOrEqual(prev);
      prev = px!;
    }
  });

  it("очень длинное число остаётся одной строкой и целиком — не обрезано, без многоточия", () => {
    const h = html({ label: "Рублей", value: 1234567890123456 });
    expect(valueClass(h)).toContain("whitespace-nowrap");
    expect(valueClass(h)).toContain("text-xs");
    expect(valueClass(h)).not.toMatch(/truncate|text-ellipsis|overflow-hidden/);
    expect(valueOf(h)).toBe(formatTileNumber(1234567890123456));
    expect(valueOf(h).replace(new RegExp(NBSP, "g"), "")).toBe("1234567890123456");
  });

  it("разряды не рвутся на две строки: между группами только неразрывный пробел", () => {
    const s = formatTileNumber(1234567);
    expect(s).toBe(`1${NBSP}234${NBSP}567`);
    expect(s).not.toMatch(/ /); // обычного пробела нет
  });

  it("плитка может сжиматься в колонке сетки (min-w-0), подпись переносится, а не выпирает", () => {
    const h = html({ label: "Очень длинная подпись плитки, которая не должна ломать колонку", value: 5 });
    expect(h).toContain("min-w-0");
    expect(h).toContain("break-words");
  });
});

describe("К4 StatTile: форма плитки одна (Р6)", () => {
  it("радиус 16, рамка, внутри 16 → 24 с 640 px, промежуток 4; сырых цветов нет", () => {
    const h = html({ label: "Товаров", value: 5 });
    for (const c of ["rounded-2xl", "border-secondary", "bg-primary", "p-4", "sm:p-6", "gap-1"]) expect(h).toContain(c);
    expect(h).not.toMatch(/#[0-9a-f]{3,8}\b|bg-white|text-gray|rgb\(/i);
  });

  it("className экрана дописывается, но не заменяет вид", () => {
    const h = html({ label: "Товаров", value: 5, className: "col-span-2" });
    expect(h).toContain("col-span-2");
    expect(h).toContain("rounded-2xl");
  });
});

describe("К4 StatTile: помощники", () => {
  it("hasNumber: ноль — число, всё остальное нечисловое — нет", () => {
    expect(hasNumber(0)).toBe(true);
    expect(hasNumber(-1.5)).toBe(true);
    for (const v of [null, undefined, Number.NaN, Number.NEGATIVE_INFINITY, "5", {}]) expect(hasNumber(v)).toBe(false);
  });

  it("tileState: ноль — zero даже с attention; пусто — empty; >0 с attention — attention", () => {
    expect(tileState(0)).toBe("zero");
    expect(tileState(0, true)).toBe("zero");
    expect(tileState(null)).toBe("empty");
    expect(tileState(undefined, true)).toBe("empty");
    expect(tileState(5)).toBe("value");
    expect(tileState(5, true)).toBe("attention");
  });

  it("дробное — запятая и не больше двух знаков", () => {
    expect(formatTileNumber(1234.5)).toBe(`1${NBSP}234,5`);
    expect(formatTileNumber(0.126)).toBe("0,13");
  });
});
