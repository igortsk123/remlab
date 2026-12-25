import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// d1, круг 2 (25.12): три обязательные правки. Разметка проверяется готовой, а не только текстом исходника.
(globalThis as { React?: unknown }).React = React;
const { BrandMark } = await import("@/components/lk/BrandMark");
const { Summary } = await import("@/components/lk/LimitView");
const { legendLow } = await import("@/lib/lk/limit-view");
const src = (f: string) => readFileSync(f, "utf8");

describe("круг 3: вход и плитка «R»", () => {
  it("знак — плитка с буквой R (не кружок), один и тот же на входе и в кабинете", () => {
    const h = renderToStaticMarkup(createElement(BrandMark, {}));
    expect(h).toContain("rounded-md");
    expect(h).not.toContain("rounded-full");
    expect(h).toMatch(/>\s*R\s*</);
    expect(src("components/lk/LoginForm.tsx")).toContain("<BrandMark");
    expect(src("components/lk/LoginForm.tsx")).not.toContain("rounded-full bg-brand-solid");
    expect(src("components/lk/Shell.tsx")).toContain("<BrandMark />");
  });
});

describe("круг 3: «Задания» на телефоне — срок тура внутри карточки, вторая строка серая и без точки", () => {
  it("подпись «Тур до»; на телефоне дата и под ней «осталось …» серым, без «·»; на ПК одна строка «дата · осталось …»", () => {
    const t = src("components/lk/PlansView.tsx");
    expect(t).toContain(">Тур до<");
    const phone = t.slice(t.indexOf("Телефон: карточки"));
    expect(phone).not.toContain("Тур действует до");
    expect(phone).toContain("<Tour p={p} wrap />");
    const tour = t.slice(t.indexOf("function Tour"), t.indexOf("function Banner"));
    const wrapBranch = tour.slice(tour.indexOf("if (wrap)"), tour.indexOf("return (\n    <span className=\"whitespace-nowrap tabular-nums"));
    expect(wrapBranch).toContain("flex-col");
    expect(wrapBranch).toContain("text-tertiary\">{left}<");
    expect(wrapBranch).not.toContain("·");
    expect(tour).toContain("· {left}");   // ПК — прежняя одна строка
  });
});

describe("круг 3: плашки «Мало» и «Пакет закончился» — тёмный текст, цвет значку и рамке", () => {
  it("«Лимит»: текст плашки text-primary, а не жёлтый/красный; цвет у значка", () => {
    const t = src("components/lk/LimitView.tsx");
    const banner = t.slice(t.indexOf("function Banner"), t.indexOf("function Legend"));
    expect(banner).not.toContain("text-warning-primary");
    expect(banner).not.toMatch(/bg-error-primary text-error-primary/);   // цвет текста плашки — не красный
    expect(banner).toMatch(/bg-error-primary text-primary/);
    expect(banner).toMatch(/bg-\[var\(--color-bg-warning-primary\)\] text-primary/);
    expect(banner).toMatch(/<AlertTriangle[^>]*text-error-primary/);   // значок красный
    expect(banner).toMatch(/<AlertTriangle[^>]*text-utility-yellow-700/);   // значок жёлтый
  });
  it("«Задания»: плашка «Пакет закончился» — тоже тёмный текст", () => {
    const t = src("components/lk/PlansView.tsx");
    const banner = t.slice(t.indexOf("function Banner"), t.indexOf("export function PlansView"));
    expect(banner).toContain("bg-error-primary p-4 text-primary");
    expect(banner).not.toMatch(/p-4 text-error-primary/);
    expect(banner).toMatch(/<AlertTriangle[^>]*text-error-primary/);
  });
});

describe("круг 3, пожелания d1: «7» крупно на ПК и легенда «Мало» числом письма", () => {
  it("крупное число «осталось» — text-display-xs на телефоне и md:text-display-md на ПК", () => {
    const h = renderToStaticMarkup(createElement(Summary, { state: "active", remaining: 7, size: 10 }));
    expect(h).toMatch(/text-display-xs[^"]*md:text-display-md[^>]*>7<\/span>/);
  });
  it("легенда «Мало»: число — то же lowAt, что в «Письмо придёт, когда останется N»; без «15 %»", () => {
    expect(legendLow(1, true)).toBe("осталось 1 и меньше, пишем письмо");
    expect(legendLow(15, true)).toBe("осталось 15 и меньше, пишем письмо");
    expect(legendLow(2, false)).toBe("осталось 2 и меньше");
    const t = src("components/lk/LimitView.tsx");
    expect(t).toContain("<Legend lowAt={d.lowAt} lowMail={d.lowMail} />");
    expect(t).toContain("legendLow(lowAt, lowMail)");
    expect(t).not.toMatch(/осталось 15\s%/);
  });
});
