import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Z177-n47 (без базы, по готовой разметке). 1) Плитки тарифной сетки «Лимит»: объём и цена — столбиком внутри плитки, объём переносится,
// цена с «₽/шт.» одной строкой; плитка не держит текст в одну строку (раньше кнопка дизайн-системы давала whitespace-nowrap и строчный span:
// «1 000–1 999 шт.100 ₽/шт.» в строку за край). 2) «Проверка подключения» из «Админ»: выбор компании не шире колонки (min-w-0) и `?p=<id>` выбирает компанию.
// 3) Мелочи «Проверки API» (находки a6): занятый номер и битый файл — простыми словами страницы (контракт API не трогаем), окно отзыва служебного ключа,
// выбор компании — название без id (id серым ниже), колонка max-w-3xl.
(globalThis as { React?: unknown }).React = React;
const { Prices } = await import("@/components/lk/LimitView");
const { tiers } = await import("@/lib/lk/limit-view");
const { ApiProverkaView, message, companyLabel } = await import("@/components/lk/ApiProverkaView");
const { RevokeForm, SERVICE_KEY_REVOKE } = await import("@/components/lk/KeyDialogs");
const { FILE_DAMAGED } = await import("@/lib/trial/steps");
const { PARTNER_API_ERRORS } = await import("@/contracts/partner-api");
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

describe("n47-2: «Проверка подключения» из каркаса «Админ»", () => {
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

describe("n47-3: мелочи «Проверки API»", () => {
  it("занятый номер — словами страницы про «Номер», без externalRef; фраза контракта API для партнёров прежняя", () => {
    const t = message({ status: 422, body: { error: "ref_conflict", message: PARTNER_API_ERRORS.ref_conflict } });
    expect(t).toBe("Этот номер уже занят другой планировкой. Впишите другой номер или оставьте поле пустым.");
    expect(t).not.toContain("externalRef");
    expect(PARTNER_API_ERRORS.ref_conflict).toContain("externalRef");          // контракт и README не менялись
  });

  it("битый файл — та же фраза, что в /try (FILE_DAMAGED из lib/trial/steps, не копия), без EXIF", () => {
    const t = message({ status: 422, body: { error: "file_damaged", message: PARTNER_API_ERRORS.file_damaged } });
    expect(t).toBe(FILE_DAMAGED.ru);
    expect(t).not.toMatch(/EXIF|метаданн/);
    const v = src("components/lk/ApiProverkaView.tsx");
    expect(v).toMatch(/import \{ FILE_DAMAGED \} from "@\/lib\/trial\/steps"/);
    expect(v).not.toContain(FILE_DAMAGED.ru);                                      // не копией
    expect(message({ status: 429, body: { error: "rate_limited", message: "фраза API" } })).toBe("фраза API");   // прочие — как прежде
  });

  it("окно «Отозвать ключ»: у служебного ключа — одна фраза про страницу, без «сайт» и «поставить на сайт»; у обычного — прежние", () => {
    const sl = renderToStaticMarkup(createElement(RevokeForm, { target: { id: "0123456789abcdef", label: "Проверка подключения (тест-сайт)", service: true }, onClose: noop, onDone: noop }));
    expect(sl).toContain(SERVICE_KEY_REVOKE);
    expect(sl).toContain("Этот ключ нужен только странице «Проверка подключения». Он не стоит ни на каком сайте; при отзыве страница сама выпустит новый.");
    expect(sl).not.toContain("сайт с этим ключом");
    expect(sl).not.toContain("поставить его на сайт");
    const ob = renderToStaticMarkup(createElement(RevokeForm, { target: { id: "0123456789abcdef", label: "Сайт" }, onClose: noop, onDone: noop }));
    expect(ob).toContain("С этой минуты сайт с этим ключом не сможет отправлять планировки.");
    expect(ob).not.toContain("служебный ключ");
    expect(src("components/lk/KeysView.tsx")).toContain("setRevoke({ id: k.id, label: name, service: k.service === true })");
    expect(src("lib/lk/keys.ts")).toContain("'proverka' = any(k.scopes) as service");   // признак — по праву proverka, не по названию
  });

  it("выбор компании: строка — название целиком без id; id — серым под выбором; повтор названия — с id", () => {
    const cs = [{ id: "test-a", name: "Студия «Очень длинное название компании для проверки ширины выбора»" }, { id: "test-b", name: "Бэ", stopped: true }, { id: "test-c", name: "Бэ" }];
    expect(companyLabel(cs[0]!, cs)).toBe(cs[0]!.name);
    expect(companyLabel(cs[1]!, cs)).toBe("Бэ (остановлена) · test-b");
    const h = renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://stend.test", companies: cs, pick0: "test-a" }));
    expect(h).toMatch(/<option value="test-a" selected="">Студия «Очень длинное название компании для проверки ширины выбора»<\/option>/);
    expect(h).toMatch(/data-testid="proverka-id"[^>]*>test-a</);
    expect(h).toMatch(/class="break-all text-sm text-tertiary" data-testid="proverka-id"/);
  });

  it("колонка шире на ПК: max-w-3xl (было max-w-2xl), телефон — как был (ширина по экрану)", () => {
    const h = renderToStaticMarkup(createElement(ApiProverkaView, { appUrl: "https://stend.test", companies: [] }));
    expect(h).toMatch(/^<div class="flex max-w-3xl flex-col gap-6">/);
    expect(h).not.toContain("max-w-2xl");
  });
});
