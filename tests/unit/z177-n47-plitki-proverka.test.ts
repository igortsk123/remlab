import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Z177-n47 (без базы, по готовой разметке). 1) Плитки тарифной сетки «Лимит»: объём и цена — столбиком внутри плитки, объём переносится,
// цена с «₽/шт.» одной строкой; плитка не держит текст в одну строку (раньше кнопка дизайн-системы давала whitespace-nowrap и строчный span:
// «1 000–1 999 шт.100 ₽/шт.» в строку за край). 2) «Проверка API» из «Админ»: выбор компании не шире колонки (min-w-0) и `?p=<id>` выбирает компанию.
(globalThis as { React?: unknown }).React = React;
const { Prices } = await import("@/components/lk/LimitView");
const { tiers } = await import("@/lib/lk/limit-view");
const { ApiProverkaView } = await import("@/components/lk/ApiProverkaView");
const src = (f: string) => readFileSync(f, "utf8");
const noop = () => undefined;
const tiles = (h: string) => [...h.matchAll(/<button[^>]*data-testid="tarif-plitka"[^>]*>([\s\S]*?)<\/button>/g)];
const classOf = (tag: string) => /class="([^"]*)"/.exec(tag)?.[1] ?? "";

describe("n47-1: плитки тарифной сетки не вылезают", () => {
  it("на каждую ступень — плитка; плитка переносит строки, содержимое столбиком на всю ширину плитки", () => {
    const h = renderToStaticMarkup(createElement(Prices, { onPick: noop, disabled: false }));
    const all = [...h.matchAll(/<button[^>]*data-testid="tarif-plitka"[^>]*>/g)].map((m) => m[0]);
    expect(all.length).toBe(tiers().length);
    for (const tag of all) {
      const c = classOf(tag).split(/\s+/);
      expect(c).toContain("whitespace-normal");
      expect(c).not.toContain("whitespace-nowrap");   // класс кнопки по умолчанию снят (cx = tailwind-merge)
      expect(c).toContain("min-w-0");
      for (const k of ["*:data-text:flex", "*:data-text:flex-col", "*:data-text:w-full", "*:data-text:min-w-0"]) expect(c).toContain(k);
      expect(c).not.toContain("flex-col");   // столбик — у содержимого (span data-text), а не у самой кнопки: там он не действовал
    }
  });

  it("объём и цена — отдельные строки; цена с «₽/шт.» не рвётся; между объёмом и «шт.» неразрывный пробел", () => {
    const h = renderToStaticMarkup(createElement(Prices, { onPick: noop, disabled: false }));
    const t = tiles(h);
    expect(t.length).toBe(tiers().length);
    for (const [, inner] of t) {
      expect(inner).toMatch(/data-testid="tarif-obem"[^>]*>[^<]* шт\.</);
      expect(inner).toMatch(/class="whitespace-nowrap[^"]*"[^>]*data-testid="tarif-cena"[^>]*>[^<]* ₽<span[^>]*>\/шт\.<\/span>/);
    }
    const ten = tiers().findIndex((x) => x.label.includes("10 000") || x.label.includes("10 000"));
    expect(ten).toBeGreaterThanOrEqual(0);   // самая длинная подпись — «10 000–19 999 шт.» — тоже в плитке
  });

  it("без договора плитки неактивны, раскладка та же", () => {
    const h = renderToStaticMarkup(createElement(Prices, { onPick: noop, disabled: true }));
    const all = [...h.matchAll(/<button[^>]*data-testid="tarif-plitka"[^>]*>/g)].map((m) => m[0]);
    expect(all.length).toBe(tiers().length);
    for (const tag of all) {
      expect(tag).toMatch(/\sdisabled=""/);
      expect(classOf(tag)).toContain("whitespace-normal");
    }
  });
});

describe("n47-2: «Проверка API» из каркаса «Админ»", () => {
  const companies = [
    { id: "test-a", name: "Студия «Очень длинное название компании для проверки ширины выбора»", stopped: false },
    { id: "test-b", name: "Бэ", stopped: true },
  ];

  it("выбор компании и выбор планировки — не шире колонки: w-full min-w-0, текст под стрелкой не лезет", () => {
    const h = renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://stend.test", companies }));
    const sel = /<select[^>]*data-testid="proverka-company"[^>]*>/.exec(h)![0];
    for (const k of ["w-full", "min-w-0", "truncate", "pr-9"]) expect(classOf(sel).split(/\s+/)).toContain(k);
    expect(src("components/lk/ApiProverkaView.tsx").match(/selectClassName="w-full min-w-0 truncate pr-9"/g)?.length).toBe(2);
  });

  it("?p=<id> выбирает компанию из списка; чужой id — «— выберите —»", () => {
    const on = renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://stend.test", companies, pick0: "test-b" }));
    expect(on).toMatch(/<option value="test-b" selected="">/);
    expect(on).toContain('data-testid="proverka-kto"');
    const off = renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://stend.test", companies, pick0: "chuzhoj" }));
    expect(off).toMatch(/<option value="" selected="">/);
    expect(off).not.toContain('data-testid="proverka-kto"');
    const page = src("app/lk/api-proverka/page.tsx");
    expect(page).toContain("pick0={pickOf((await searchParams)?.p)}");
  });
});
