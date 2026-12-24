import * as React from "react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { PausedNotice } from "@/components/trial/PausedNotice";
import { BUYER_TEXT, buyerLaterView, buyerPartnerName } from "@/contracts/partner-api";

vi.stubGlobal("React", React);   // vitest собирает .tsx классическим JSX — React нужен глобально

// Шаг 7 ЛК (кадр 4в, указания d1): покупателю партнёра, когда сайту не принимают планировки, — спокойное «сейчас недоступно», без слов про пакет, лимит, оплату,
// ошибку, 402/429 и внутренних кодов; имя сайта — короткое, без «ООО» и кавычек юрлица. Слова — в одной константе (`BUYER_TEXT`), их же обещает экран «Лимит».
const FORBIDDEN = [/пакет/i, /лимит/i, /квот/i, /ключ/i, /оплат/i, /ошибк/i, /исчерп/i, /повтор/i, /\b4(02|29)\b/, /limit/i, /package/i, /quota/i, /exhaust/i, /\bkey\b/i, /api/i, /error/i, /payment/i, /retry/i];
const unescape = (h: string) => h.replace(/&#x27;/g, "'").replace(/&quot;/g, "\"").replace(/&amp;/g, "&");

describe("страница покупателя «сейчас недоступно» (/try/later)", () => {
  for (const lang of ["ru", "en"] as const) {
    for (const name of ["Домклик", null]) {
      it(`${lang}, ${name ?? "без имени"}: в строках и в разметке нет слов про пакет, лимит, оплату, ошибку, коды`, () => {
        const v = buyerLaterView(lang, name);
        const html = unescape(renderToStaticMarkup(createElement(PausedNotice, { view: v })));
        for (const text of [v.title, v.text, v.back, v.tab, html.replace(/<[^>]*>/g, " ")]) {
          for (const re of FORBIDDEN) expect(text, `${lang}: «${text}» ~ ${re}`).not.toMatch(re);
        }
        expect(html).toContain("<h1");
        expect(html).toContain(v.title);
        expect(html).toContain(v.text);
        for (const s of [v.text, v.back, v.tab]) {
          expect(s).not.toContain("{name}");
          if (name) expect(s).toContain(name);
        }
      });
    }
  }

  it("слова d1 дословно: RU и EN, с именем и без", () => {
    expect(buyerLaterView("ru", "Домклик")).toEqual({ title: "3D-тур сейчас недоступен", text: "Сайт «Домклик» временно не принимает новые планировки. Попробуйте позже.",
      back: "Вернуться на сайт «Домклик»", tab: "3D-тур недоступен — Домклик" });
    expect(buyerLaterView("ru", null)).toEqual({ title: "3D-тур сейчас недоступен", text: "Этот сайт временно не принимает новые планировки. Попробуйте позже.",
      back: "Вернуться на сайт", tab: "3D-тур недоступен" });
    expect(buyerLaterView("en", "Domclick")).toEqual({ title: "3D tour is unavailable right now", text: "Domclick isn't taking new floor plans at the moment. Please try again later.",
      back: "Back to Domclick", tab: "3D tour unavailable — Domclick" });
    expect(buyerLaterView("en", "")).toMatchObject({ text: "This site isn't taking new floor plans at the moment. Please try again later.", back: "Back to the site" });
  });

  it("имя: без ООО/АО/ИП/LLC и кавычек юрлица; пустое и мусорное → null; «$&» в имени не ломает подстановку", () => {
    expect(buyerPartnerName("ООО «Домклик»")).toBe("Домклик");
    expect(buyerPartnerName("  ИП   Иванов  ")).toBe("Иванов");
    expect(buyerPartnerName("LLC \"Plan Pro\"")).toBe("Plan Pro");
    expect(buyerPartnerName("Домклик")).toBe("Домклик");
    expect(buyerPartnerName("«»")).toBeNull();
    expect(buyerPartnerName("   ")).toBeNull();
    expect(buyerPartnerName(null)).toBeNull();
    expect(buyerLaterView("ru", "A$&B").text).toContain("«A$&B»");
  });

  it("обещание на экране «Лимит» — те же слова, что у покупателя: заголовок + «Попробуйте позже.»", () => {
    expect(BUYER_TEXT.limit_exhausted.ru.promise).toBe(`${BUYER_TEXT.limit_exhausted.ru.title}. Попробуйте позже.`);
    expect(BUYER_TEXT.limit_exhausted.en.promise).toBe(`${BUYER_TEXT.limit_exhausted.en.title}. Please try again later.`);
  });

  it("кнопка «Вернуться на сайт» на сервере не рисуется (назад некуда, пока страницу не открыл браузер): без неё страница не пустая", () => {
    const html = renderToStaticMarkup(createElement(PausedNotice, { view: buyerLaterView("ru", "Домклик") }));
    expect(html).not.toContain("<button");
    expect(html).toContain("3D-тур сейчас недоступен");
  });
});
