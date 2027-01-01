import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { dSpisok, D_SPISOK_MAKET, D_SPISOK_RASHOZHDENIYA, D_SPISOK_VHOD, type DSpisokVhod } from "./fixtures/lk/m7/d-spisok";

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
  it("функция на входных макета даёт ровно вид макета (16 разделов, 5 языков, 4 шага, плашка «ВАШ_КЛЮЧ → ваш ключ»)", () => {
    expect(dSpisok(D_SPISOK_VHOD, D_SPISOK_MAKET.razdely)).toEqual(D_SPISOK_MAKET);
    expect(D_SPISOK_MAKET.schetchiki).toEqual({ razdelov: 16, yazykov: 5, shagov: 4 });
    expect(D_SPISOK_MAKET.razdely.indexOf("Примеры кода")).toBe(D_SPISOK_MAKET.razdely.indexOf("Быстрый старт") + 1);
  });

  it("предсказуемо: тот же вход — тот же вид; вход не меняется", () => {
    const vhod = structuredClone(D_SPISOK_VHOD);
    const a = dSpisok(D_SPISOK_VHOD, D_SPISOK_MAKET.razdely);
    expect(dSpisok(D_SPISOK_VHOD, D_SPISOK_MAKET.razdely)).toEqual(a);
    expect(D_SPISOK_VHOD).toEqual(vhod);
  });

  it("оглавление страницы — те же 16 разделов в том же порядке, что в макете, кроме записанных расхождений подписи", () => {
    const zamena = new Map(D_SPISOK_RASHOZHDENIYA.map((r) => [r.maket, r.stranica]));
    const ozhidaemo = D_SPISOK_MAKET.razdely.map((r) => zamena.get(r) ?? r);
    expect(razdelyStranicy(D_SPISOK_VHOD)).toEqual(ozhidaemo);
    // каждая запись расхождения относится к разделу макета и меняет подпись (иначе запись лишняя и прячет настоящее совпадение)
    for (const r of D_SPISOK_RASHOZHDENIYA) {
      expect(D_SPISOK_MAKET.razdely).toContain(r.maket);
      expect(r.stranica).not.toBe(r.maket);
    }
    expect(D_SPISOK_RASHOZHDENIYA).toHaveLength(1);
  });

  it("языки и шаги страницы — как в макете; активны первый язык и первый шаг", () => {
    expect(yazykiStranicy(D_SPISOK_VHOD)).toEqual(D_SPISOK_MAKET.yazyki);
    expect(shagiStranicy(D_SPISOK_VHOD)).toEqual(D_SPISOK_MAKET.shagi);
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
