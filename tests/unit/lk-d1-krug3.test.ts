import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// d1, круг 2 (25.12): три обязательные правки. Разметка проверяется готовой, а не только текстом исходника.
(globalThis as { React?: unknown }).React = React;
const { BrandMark } = await import("@/components/lk/BrandMark");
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

describe("круг 3: «Задания» на телефоне — срок тура внутри карточки", () => {
  it("подпись «Тур до», значение с переносом между датой и «осталось …», каждая часть не рвётся", () => {
    const t = src("components/lk/PlansView.tsx");
    expect(t).toContain(">Тур до<");
    const phone = t.slice(t.indexOf("Телефон: карточки"));
    expect(phone).not.toContain("Тур действует до");
    expect(t).toContain("<Tour p={p} wrap />");
    const tour = t.slice(t.indexOf("function Tour"), t.indexOf("function Banner"));
    expect(tour).toContain('wrap ? "" : "whitespace-nowrap"');
    expect(tour).toMatch(/whitespace-nowrap">\{fmtDate/);
    expect(tour).toContain("· {left}");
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
