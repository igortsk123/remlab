// Z177-n57 (правила интерфейса, раздел Б): наведение на кнопки secondary, выбранный пункт фильтра (FilterGroup) и пункты меню берут токены
// `bg-primary_hover` / `bg-secondary_hover`. В Untitled UI это холодные neutral-50/100 — на креме кабинета (`bg-primary` 251 248 243) почти не видно
// (контраст 1,01) и выбивается из тёплой палитры. Переопределены в `styles/brand.css`; тест держит, чтобы наведение было заметно и тёплым.

import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const css = readFileSync("styles/brand.css", "utf8");
const rgb = (name: string): number[] => {
  const v = new RegExp(`--color-${name}:\\s*([^;]+);`).exec(css)?.[1]?.trim() ?? "";
  const ref = /^var\(--color-([\w-]+)\)$/.exec(v);
  if (ref?.[1]) return rgb(ref[1]);
  const m = /^rgb\((\d+) (\d+) (\d+)\)$/.exec(v);
  if (!m) throw new Error(`нет токена ${name} в brand.css`);
  return [Number(m[1]), Number(m[2]), Number(m[3])];
};
const lum = (c: number[]) => {
  const [r, g, b] = c.map((x) => (x / 255 <= 0.04045 ? x / 255 / 12.92 : ((x / 255 + 0.055) / 1.055) ** 2.4)) as [number, number, number];
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
};
const contrast = (a: number[], b: number[]) => (Math.max(lum(a), lum(b)) + 0.05) / (Math.min(lum(a), lum(b)) + 0.05);

describe("токены наведения — заметны на креме кабинета", () => {
  it("bg-primary_hover отличим от bg-primary, bg-secondary_hover — от bg-secondary", () => {
    expect(contrast(rgb("bg-primary"), rgb("bg-primary_hover"))).toBeGreaterThanOrEqual(1.05);
    expect(contrast(rgb("bg-secondary"), rgb("bg-secondary_hover"))).toBeGreaterThanOrEqual(1.05);
  });

  it("тёплые: красный канал не ниже синего (не холодный серый)", () => {
    for (const t of ["bg-primary_hover", "bg-secondary_hover"]) {
      const [r, , b] = rgb(t) as [number, number, number];
      expect(r - b).toBeGreaterThanOrEqual(8);
    }
  });
});
