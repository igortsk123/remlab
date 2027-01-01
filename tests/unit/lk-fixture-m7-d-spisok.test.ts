import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { dSpisok, D_SPISOK_MAKET, D_SPISOK_RASHOZHDENIYA, D_SPISOK_VHOD, stranicaPoMaketu, type DSpisokVhod } from "./fixtures/lk/m7/d-spisok";

// M7 «Инструкция для программиста», состояние d-spisok (план Астры №628, Z3130): данные из макета собираются из известных входных значений,
// вид предсказуем и совпадает с тем, что рисует сама страница (ApiDocs + PrimeryKoda). Страницу тест не меняет.
(globalThis as { React?: unknown }).React = React;
const { ApiDocs } = await import("@/components/partner-docs/ApiDocs");
const { PrimeryKoda } = await import("@/components/partner-docs/PrimeryKoda");

const plain = (h: string): string => h.replace(/<[^>]+>/g, "").replace(/&gt;/g, ">").replace(/&amp;/g, "&").replace(/&quot;/g, '"').replace(/&#x27;/g, "'");
const props = (v: DSpisokVhod) => ({ serverNone: v.serverNone, canCreate: v.canCreate, keysHref: v.keysHref, initialLang: v.lang, initialStep: v.step, initialKey: v.key });
const primeryHtml = (v: DSpisokVhod) => renderToStaticMarkup(createElement(PrimeryKoda, props(v) as never));
const docsHtml = (v: DSpisokVhod) => renderToStaticMarkup(createElement(ApiDocs, { share: true, primery: { serverNone: v.serverNone, canCreate: v.canCreate, keysHref: v.keysHref } }));

/** «Разделы» — как их видит читатель: подписи ссылок первого оглавления страницы. */
function razdelyStranicy(v: DSpisokVhod): string[] {
  const nav = /<nav aria-label="Разделы документации"[^>]*>([\s\S]*?)<\/nav>/.exec(docsHtml(v));
  expect(nav, "оглавление на странице").not.toBeNull();
  return [...nav![1]!.matchAll(/<a [^>]*>([\s\S]*?)<\/a>/g)].map((m) => plain(m[1]!).trim());
}

function yazykiStranicy(v: DSpisokVhod): { podpis: string; aktivnyj: boolean }[] {
  return [...primeryHtml(v).matchAll(/<[^>]*role="tab"[^>]*>([\s\S]*?)<\/(?:div|button|a)>/g)].map((m) => ({ podpis: plain(m[1]!).trim(), aktivnyj: /aria-selected="true"/.test(m[0].slice(0, m[0].indexOf(">") + 1)) }));
}

function shagiStranicy(v: DSpisokVhod) {
  return [...primeryHtml(v).matchAll(/role="listitem"[^>]*><button([^>]*)>([\s\S]*?)<\/button>/g)].map((m) => {
    const [n, zagolovok, podskazka] = m[2]!.replace(/<[^>]+>/g, "|").split("|").map((s) => s.trim()).filter(Boolean);
    return { n: Number(n), zagolovok: zagolovok!, podskazka: podskazka!, aktivnyj: /aria-current="step"/.test(m[1]!) };
  });
}

describe("d-spisok: известные входные → вид из макета", () => {
  it("слова макета — дословно из izvlecheno.json: подсказки четырёх шагов и их заголовки", () => {
    expect(D_SPISOK_MAKET.shagi.map((s) => [s.zagolovok, s.podskazka])).toEqual([
      ["Отправить планировку", "Файл плана → номер задания"],
      ["Дождаться готовности", "Раз в 30 секунд, обычно 4–10 минут"],
      ["Забрать тур и чертёж", "Ссылка на тур и чертёж (SVG)"],
      ["Если ошибка", "Код и подсказка; 429 и 503 — повторить позже"],
    ]);
    expect(D_SPISOK_MAKET.razdely[9]).toBe("Сообщения на ваш адрес");
  });

  it("функция на входных даёт вид макета, как его рисует страница (16 разделов, 5 языков, 4 шага, плашка «ВАШ_КЛЮЧ → ваш ключ»)", () => {
    const naStranice = stranicaPoMaketu(D_SPISOK_MAKET);
    expect(dSpisok(D_SPISOK_VHOD, naStranice.razdely)).toEqual(naStranice);
    expect(D_SPISOK_MAKET.schetchiki).toEqual({ razdelov: 16, yazykov: 5, shagov: 4 });
    expect(D_SPISOK_MAKET.razdely.indexOf("Примеры кода")).toBe(D_SPISOK_MAKET.razdely.indexOf("Быстрый старт") + 1);
  });

  it("предсказуемо: тот же вход — тот же вид; вход не меняется", () => {
    const vhod = structuredClone(D_SPISOK_VHOD);
    const a = dSpisok(D_SPISOK_VHOD, D_SPISOK_MAKET.razdely);
    expect(dSpisok(D_SPISOK_VHOD, D_SPISOK_MAKET.razdely)).toEqual(a);
    expect(D_SPISOK_VHOD).toEqual(vhod);
  });

  it("оглавление страницы — те же 16 разделов в том же порядке, что в макете, кроме записанного расхождения подписи", () => {
    expect(razdelyStranicy(D_SPISOK_VHOD)).toEqual(stranicaPoMaketu(D_SPISOK_MAKET).razdely);
  });

  it("языки и шаги страницы — как в макете, кроме записанных расхождений подсказок; активны первый язык и первый шаг", () => {
    expect(yazykiStranicy(D_SPISOK_VHOD)).toEqual(D_SPISOK_MAKET.yazyki);
    expect(shagiStranicy(D_SPISOK_VHOD)).toEqual(stranicaPoMaketu(D_SPISOK_MAKET).shagi);
  });

  it("расхождения макета и страницы — ровно четыре (оглавление + подсказки шагов 1–3); каждая запись нужна, лишней нет, новое уронит тест", () => {
    expect(D_SPISOK_RASHOZHDENIYA).toHaveLength(4);
    expect(D_SPISOK_RASHOZHDENIYA.map((r) => (r.gde === "razdel" ? "razdel" : `shag${r.n}`))).toEqual(["razdel", "shag1", "shag2", "shag3"]);
    for (const r of D_SPISOK_RASHOZHDENIYA) {
      expect(r.stranica, "запись меняет текст (иначе прячет совпадение)").not.toBe(r.maket);
      if (r.gde === "razdel") expect(D_SPISOK_MAKET.razdely).toContain(r.maket);
      else expect(D_SPISOK_MAKET.shagi.find((s) => s.n === r.n)?.podskazka).toBe(r.maket);
    }
    // без записей страница с макетом не совпадает (записи нужны) — и по оглавлению, и по подсказкам
    expect(razdelyStranicy(D_SPISOK_VHOD)).not.toEqual(stranicaPoMaketu(D_SPISOK_MAKET, []).razdely);
    expect(shagiStranicy(D_SPISOK_VHOD)).not.toEqual(stranicaPoMaketu(D_SPISOK_MAKET, []).shagi);
    // без любой одной записи — тоже не совпадает (лишних записей нет, каждая держит своё расхождение)
    for (const [i, r] of D_SPISOK_RASHOZHDENIYA.entries()) {
      const bezOdnoj = D_SPISOK_RASHOZHDENIYA.filter((_, j) => j !== i);
      const naStranice = stranicaPoMaketu(D_SPISOK_MAKET, bezOdnoj);
      const sovpalo = JSON.stringify(razdelyStranicy(D_SPISOK_VHOD)) === JSON.stringify(naStranice.razdely) && JSON.stringify(shagiStranicy(D_SPISOK_VHOD)) === JSON.stringify(naStranice.shagi);
      expect(sovpalo, `без записи «${r.maket}» сверка обязана падать`).toBe(false);
    }
  });

  it("выбор языка и шага переключает активный пункт и на странице, и в функции", () => {
    const v: DSpisokVhod = { ...D_SPISOK_VHOD, lang: "php", step: 3 };
    const vid = dSpisok(v, D_SPISOK_MAKET.razdely);
    expect(vid.yazyki.filter((y) => y.aktivnyj).map((y) => y.podpis)).toEqual(["PHP"]);
    expect(vid.shagi.filter((s) => s.aktivnyj).map((s) => s.n)).toEqual([3]);
    expect(yazykiStranicy(v)).toEqual(vid.yazyki);
    expect(shagiStranicy(v)).toEqual(vid.shagi);
  });

  it("плашка ключа: подпись и кнопка функции совпадают с тем, что рисует страница, во всех трёх видах", () => {
    const sluchai: { v: DSpisokVhod; vid: string; knopka: string | null }[] = [
      { v: D_SPISOK_VHOD, vid: "have", knopka: "Ключи →" },
      { v: { ...D_SPISOK_VHOD, keysHref: null }, vid: "have", knopka: null },
      { v: { ...D_SPISOK_VHOD, serverNone: true }, vid: "none", knopka: "Ключи →" },
      { v: { ...D_SPISOK_VHOD, serverNone: true, canCreate: true }, vid: "none", knopka: "Создать ключ" },
      { v: { ...D_SPISOK_VHOD, key: "rl_test_demo_key_1234" }, vid: "filled", knopka: null },
    ];
    for (const { v, vid, knopka } of sluchai) {
      const p = dSpisok(v, D_SPISOK_MAKET.razdely).plashka;
      expect(p.vid).toBe(vid);
      expect(p.knopka).toBe(knopka);
      const text = plain(primeryHtml(v));
      expect(text, `${vid}: подпись`).toContain(p.tekst);
      for (const b of ["Ключи →", "Создать ключ"]) expect(text.includes(b), `${vid}: кнопка «${b}»`).toBe(b === knopka);
    }
  });

  it("пусто: нет ни одного раздела — флаг «пусто» и нули в счётчиках, остальное не ломается", () => {
    const vid = dSpisok(D_SPISOK_VHOD, []);
    expect(vid.pusto).toBe(true);
    expect(vid.schetchiki).toEqual({ razdelov: 0, yazykov: 5, shagov: 4 });
    expect(vid.razdely).toEqual([]);
    expect(dSpisok(D_SPISOK_VHOD, D_SPISOK_MAKET.razdely).pusto).toBe(false);
  });

  it("в данных нет секретов и настоящих людей: ключ только условный, адрес ключей — внутренний", () => {
    const text = JSON.stringify([D_SPISOK_VHOD, D_SPISOK_MAKET]);
    expect(text).not.toMatch(/rl_(live|test)_[A-Za-z0-9]{8,}|@|https?:\/\//);
    expect(D_SPISOK_VHOD.key).toBeNull();
  });
});
