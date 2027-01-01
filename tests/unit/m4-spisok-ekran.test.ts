import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { MagaziniOtvet } from "@/contracts/magaziny";

// Z4216 (план Астры №152): M4 «Каталог → Магазины», состояние spisok — НАСТОЯЩАЯ страница на НАСТОЯЩИХ данных. Данные — ответ боевой ручки
// `handleMagaziny` по снимку каталога из репозитория (`tests/fixtures/magaziny`, тот же формат, что пишет конвейер c3), без подставных чисел.
// Вид — макет `maket-vse/vozdukh/m4/maket.html` (k=spisok) и его «Зачем»: подпись под заголовком, строка про фиды без магазина (и когда их нет),
// таблица на ПК от 1280 px и карточки до 1279 px с теми же показателями, что колонки таблицы; «нет данных» — серым, не нулём и не зелёным.
(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);

const { handleMagaziny } = await import("@/lib/admin/magaziny/handlers");
const V = await import("@/components/admin/magaziny/ShopsView");
const { num, stampOf } = await import("@/components/admin/magaziny/model");
const { StampText } = await import("@/components/admin/magaziny/bits");
const { plural } = await import("@/lib/format/plural");
const tovarov = (n: number): string => `${num(n)} ${plural(n, "товар", "товара", "товаров")}`;

const NOW = Date.parse("2026-12-29T18:00:00Z");
const r = await handleMagaziny(new Request("http://app/api/admin/magaziny"), { isAdmin: async () => true, dir: path.join(process.cwd(), "tests/fixtures/magaziny"), now: NOW });
const DATA = (await r.json()) as MagaziniOtvet;
const list = (data: MagaziniOtvet = DATA) => html(createElement(V.ShopsList, { data, now: new Date(NOW) }));
const txt = (h: string) => h.replace(/<[^>]+>/g, "").replace(/&nbsp;/g, " ").replace(/&quot;/g, '"');
/** Текст карточек магазинов (блок `shops-cards`; карточка — `<section>` из `RowCard`, вложенных section в ней нет). */
const cards = (h: string): string[] => {
  const start = h.indexOf('data-testid="shops-cards"');
  expect(start, "нет блока карточек").toBeGreaterThan(-1);
  return h.slice(start).split("<section").slice(1).map((x) => txt(x.slice(0, x.indexOf("</section>"))));
};

describe("M4 · Магазины · spisok — настоящая страница, данные ручки", () => {
  it("ручка ответила по снимку из репозитория: 7 магазинов, есть «нет данных» в наличии и фид без магазина — всё, что нужно состоянию", () => {
    expect(r.status).toBe(200);
    expect(DATA.magaziny.length).toBe(7);
    expect(DATA.magaziny.some((m) => m.v_nalichii === null)).toBe(true);
    expect(DATA.fidy_bez_magazina?.length).toBe(1);
  });

  it("шапка как в макете: «Магазины», под ним подпись «Фиды, товары и готовность 3D», потом «Данные на …» и три плитки с числами ручки", () => {
    const t = txt(list());
    expect(V.SHOPS_LEAD).toBe("Фиды, товары и готовность 3D");
    const iH = t.indexOf("Магазины"), iL = t.indexOf(V.SHOPS_LEAD), iF = t.indexOf("Данные на"), iS = t.indexOf("Товаров");
    expect([iH >= 0, iL > iH, iF > iL, iS > iF], "порядок: заголовок → подпись → свежесть → плитки").toEqual([true, true, true, true]);
    expect(t.split(V.SHOPS_LEAD).length - 1, "подпись одна").toBe(1);
    // подпись — ОДНА общая у всех страниц магазинов (`PageHead`): вид и testid те же, что у подписи магазина («фид принят не полностью»)
    expect(list(), "подпись «Магазинов»: text-sm text-tertiary и testid shop-lead, как у подписи страницы магазина").toContain(`<p class="text-sm text-tertiary" data-testid="shop-lead">${V.SHOPS_LEAD}</p>`);
    expect(t).toContain(num(DATA.itogo.tovarov));
    expect(t).toContain(num(DATA.itogo.model_est));
    // подпись и на загрузке, и на ошибке — шапка не прыгает
    for (const h of [html(createElement(V.ShopsBody, { data: null, failed: false, onRetry: () => {} })), html(createElement(V.ShopsBody, { data: null, failed: true, onRetry: () => {} }))]) {
      expect(txt(h)).toContain(V.SHOPS_LEAD);
    }
  });

  it("строка про фиды без магазина: есть — «Фид без магазина: пусто»; нет — «Фидов без магазина нет»; снимка нет — строки нет совсем", () => {
    expect(txt(list())).toContain("Фид без магазина: пусто");
    const none = txt(list({ ...DATA, fidy_bez_magazina: [] }));
    expect(none).toContain("Фидов без магазина нет");
    expect(none).not.toContain("Фид без магазина:");
    const noSnap = list({ ...DATA, magaziny: [], fidy_bez_magazina: [], svezhest: { ...DATA.svezhest, fidy: null } });
    expect(txt(noSnap)).toContain("Снимка каталога ещё нет");
    expect(noSnap, "без снимка нельзя утверждать, что потерянных фидов нет").not.toContain("без магазина");
    // снимок есть, но файлов фидов он не знает (нет feed-freshness.json) — ручка отдаёт null, строки нет: «не знаю» ≠ «потерянных нет»
    const unknown = list({ ...DATA, fidy_bez_magazina: null });
    expect(unknown).not.toContain("без магазина");
    expect(unknown).not.toContain('data-testid="fidy-bez-magazina"');
    const two = txt(list({ ...DATA, fidy_bez_magazina: [{ fid: "a", offerov: 1, data_fajla: null }, { fid: "b", offerov: 3, data_fajla: null }] }));
    expect(two).toContain("Фиды без магазина: 1 предложение · 3 предложения");
  });

  it("ручка: пустой список файлов фидов в снимке (c3 не нашёл feed-freshness.json) → fidy_bez_magazina = null, а не []", async () => {
    const { buildMagaziny } = await import("@/lib/admin/magaziny/view");
    const { readMagaziny } = await import("@/lib/admin/magaziny/snimok");
    const snap = await readMagaziny(path.join(process.cwd(), "tests/fixtures/magaziny"));
    expect(snap).not.toBeNull();
    expect(buildMagaziny(snap, NOW).fidy_bez_magazina).toHaveLength(1);
    expect(buildMagaziny(snap && { ...snap, fajly_fidov: [] }, NOW).fidy_bez_magazina).toBeNull();
    expect(buildMagaziny(null, NOW).fidy_bez_magazina).toBeNull();
  });

  it("таблица — только на ПК от 1280 px, карточки — до 1279 px (xl), по строке и карточке на магазин, каждая ведёт в магазин", () => {
    const h = list();
    expect(h).toContain('class="hidden xl:block"');
    expect(h).toMatch(/class="[^"]*\bxl:hidden\b[^"]*" data-testid="shops-cards"/);
    expect(h, "старый порог 768 px остался").not.toMatch(/hidden md:block|\bmd:hidden\b/);
    const c = cards(h);
    expect(c).toHaveLength(DATA.magaziny.length);
    for (const m of DATA.magaziny) expect(h.split(`href="/admin/magaziny/${m.id}"`).length - 1, m.domain).toBeGreaterThanOrEqual(2);   // строка таблицы + карточка
  });

  it("карточка — те же семь показателей, что строка таблицы, числами ручки: товаров, активных, в наличии, модель есть (принято), запуск, статус", () => {
    const c = cards(list());
    DATA.magaziny.forEach((m, i) => {
      const k = c[i]!;
      const nal = m.v_nalichii === null ? "нет данных" : num(m.v_nalichii);
      expect(k, m.domain).toContain(`${tovarov(m.tovarov)} · активных ${num(m.aktivnyh)} · в наличии ${nal}`);
      const zapusk = m.obnovlen ? txt(html(createElement(StampText, { stamp: stampOf(m.obnovlen) }))) : "нет успеха";
      expect(zapusk.trim(), m.domain).not.toBe("");
      expect(k, m.domain).toContain(`модель есть ${num(m.model_est)} (из них принято ${m.model_prinyato === null ? "нет данных" : num(m.model_prinyato)}) · запуск ${zapusk}`);
      expect(k, m.domain).toContain(m.status);
      expect(V.cardCounts(m)).toBe(`${tovarov(m.tovarov)} · активных ${num(m.aktivnyh)} · в наличии ${nal}`);
    });
  });

  it("«нет данных» — серым, никогда не зелёным и не нулём", () => {
    const h = list();
    const m = DATA.magaziny.find((x) => x.v_nalichii === null)!;
    expect(V.cardCounts(m)).toContain("в наличии нет данных");
    expect(V.cardCounts(m)).not.toMatch(/в наличии 0\b/);
    expect(h, "«нет данных» в зелёном теге").not.toMatch(/class="[^"]*(success|text-green|bg-green)[^"]*"[^>]*>[^<]*нет данных/);
    const noSnap = list({ ...DATA, magaziny: [], svezhest: { ...DATA.svezhest, fidy: null } });
    expect(noSnap).not.toMatch(/class="[^"]*(success|text-green|bg-green)[^"]*"[^>]*>[^<]*нет данных/);
  });
});
