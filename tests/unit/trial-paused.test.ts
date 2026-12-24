import * as React from "react";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { PausedNotice } from "@/components/trial/PausedNotice";
import { TRIAL_LANGS, textOf } from "@/lib/trial/i18n";

vi.stubGlobal("React", React);   // vitest собирает .tsx классическим JSX — React нужен глобально

// Шаг 7 ЛК (кадр 4в): покупателю партнёра, когда сайту не принимают планировки, — спокойное «сейчас не получится», без слов про пакет, лимит, партнёра,
// 402/429 и внутренних кодов. Проверяем и сами строки, и готовую разметку на обоих языках.
const FORBIDDEN = [/пакет/i, /лимит/i, /партн[её]р/i, /квот/i, /ключ/i, /\b4(02|29)\b/, /limit/i, /package/i, /partner/i, /quota/i, /exhaust/i, /\bkey\b/i, /api/i];

describe("страница покупателя «сейчас не получится» (/try/later)", () => {
  for (const [lang] of TRIAL_LANGS) {
    it(`${lang}: в строках и в разметке нет слов про пакет, лимит, партнёра, коды`, () => {
      const t = textOf(lang);
      const html = renderToStaticMarkup(createElement(PausedNotice, { lang })).replace(/&#x27;/g, "'");   // React экранирует апостроф
      for (const text of [t.paused.title, t.paused.text, t.paused.back, t.meta.pausedTitle, html.replace(/<[^>]*>/g, " ")]) {
        for (const re of FORBIDDEN) expect(text, `${lang}: «${text}» ~ ${re}`).not.toMatch(re);
      }
      expect(html).toContain(t.paused.title);
      expect(html).toContain(t.paused.text);
      expect(html).toContain("<h1");
    });
  }

  it("кнопка «Вернуться на сайт» на сервере не рисуется (назад некуда, пока страницу не открыл браузер): без неё страница не пустая", () => {
    const html = renderToStaticMarkup(createElement(PausedNotice, { lang: "ru" }));
    expect(html).not.toContain("<button");
    expect(html).toContain("Сейчас не получится сделать 3D-тур");
  });
});
