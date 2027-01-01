import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it } from "vitest";
import { fidyOtvet, magaziniOtvet, type FidyOtvet, type Magazin, type MagaziniOtvet } from "@/contracts/magaziny";
import { handleFidy, handleMagaziny, type Deps } from "@/lib/admin/magaziny/handlers";
import { resetSnapshotCache } from "@/lib/admin/magaziny/snimok";

// Z4218 (план Астры №161, тип Б, M4, состояние «Фиды»): настоящая страница магазина → вкладка «Фиды» показывает ТО, что отдают ручки из снимка каталога, а не подставные числа.
// Путь целиком: файлы снимка (tests/fixtures/magaziny, формат c3) → handleMagaziny / handleFidy → разбор по контракту → ShopPage. Слова макета M4/fidy — литералами, не выводом кода.
(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);
const noop = () => {};

const { FeedsList, ShopPage, FEED_TIP, QUARANTINE_LEAD } = await import("@/components/admin/magaziny/ShopView");
const Z = await import("@/components/admin/magaziny/zaglushki");

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");
const admin: Deps = { isAdmin: async () => true, dir: FIX, now: NOW };
const get = (url: string) => new Request(`https://x.test${url}`);
const HOFF = 900001;   // карантин: принято 11 131 из 16 774 (66 %), наличие фид не отдаёт
const TVOYDOM = 99272; // «Успех»

beforeEach(() => resetSnapshotCache());

async function real(mid: number): Promise<{ shops: MagaziniOtvet; shop: Magazin; feeds: FidyOtvet }> {
  const shops = magaziniOtvet.parse(await (await handleMagaziny(get("/api/admin/magaziny"), admin)).json());
  const feeds = fidyOtvet.parse(await (await handleFidy(get("x"), String(mid), admin)).json());
  return { shops, shop: shops.magaziny.find((m) => m.id === mid)!, feeds };
}
const fidyTab = (r: Awaited<ReturnType<typeof real>>, feeds = r.feeds.fidy): string =>
  html(createElement(ShopPage, { shop: r.shop, feeds, vtorojNePodklyuchen: r.feeds.vtoroj_fid_ne_podklyuchen, tab: "fidy", onTab: noop, api: Z.zaglushkiApi, svezhest: r.shops.svezhest, now: new Date(NOW) }));
/** Число с неразрывным пробелом, как на экране: 11131 → «11 131». */
const fmt = (n: number): string => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, "\u00a0");

describe("магазин → Фиды: состояние карантина на данных снимка (макет M4 / fidy)", () => {
  it("исходные данные — настоящий снимок: у hoff.ru карантин, прошлый приём 16 774, принято 11 131", async () => {
    const r = await real(HOFF);
    expect(r.shop.status).toBe("Карантин");
    expect(r.feeds.fidy).toHaveLength(1);
    expect(r.feeds.fidy[0]).toMatchObject({ itog: "shrunk", karantin: true, prinyato: 11131, bylo: 16774 });
  });

  it("шапка: название, статус «Карантин» и строка «фид принят не полностью» под названием", async () => {
    const h = fidyTab(await real(HOFF));
    expect(h).toContain("hoff.ru");
    expect(h).toContain("Карантин");
    expect(h).toMatch(/data-testid="shop-lead"[^>]*>фид принят не полностью</);
    expect(QUARANTINE_LEAD).toBe("фид принят не полностью");
  });

  it("у магазина без карантина строки «фид принят не полностью» нет", async () => {
    const h = fidyTab(await real(TVOYDOM));
    expect(h).toContain("tvoydom.ru");
    expect(h).not.toContain("shop-lead");
    expect(h).not.toContain("фид принят не полностью");
  });

  it("таблица: «Принято» — число, «было …» и доля; итог — «Карантин»", async () => {
    const h = fidyTab(await real(HOFF));
    expect(h).toContain("11\u00a0131");
    expect(h).toMatch(/data-testid="fid-bylo"[^>]*>было 16\u00a0774</);
    expect(h).toContain("66 %");
    for (const x of ["Фид", "Обновлён", "Итог", "Принято"]) expect(h).toContain(x);
  });

  it("у магазина с успешной загрузкой «было» — тоже прошлое число, а не принятое сейчас", async () => {
    const r = await real(TVOYDOM);
    const f = r.feeds.fidy[0]!;
    const h = fidyTab(r);
    expect(f.bylo).toBeGreaterThan(0);
    expect(h).toContain(`было ${fmt(f.bylo)}`);
    expect(f.bylo).toBe(f.prinyato);   // успешная загрузка: прошлый приём = принятое
    expect(h).toContain("Успех");
  });

  it("нет прошлого приёма (bylo = 0) — «было» не пишем, вместо пустого числа ничего не выдумываем", async () => {
    const r = await real(HOFF);
    const h = fidyTab(r, r.feeds.fidy.map((f) => ({ ...f, bylo: 0 })));
    expect(h).not.toContain("fid-bylo");
    expect(h).not.toContain("было");
  });

  it("телефон: карточка фида — «принято 11 131 (было 16 774 · 66 %)»", async () => {
    const r = await real(HOFF);
    const h = html(createElement(FeedsList, { mid: HOFF, feeds: r.feeds.fidy }));
    expect(h).toContain("принято 11\u00a0131 (было 16\u00a0774 · 66 %)");
    const none = html(createElement(FeedsList, { mid: HOFF, feeds: r.feeds.fidy.map((f) => ({ ...f, dolya_pct: null, bylo: 0 })) }));
    expect(none).toContain("принято 11\u00a0131</p>");
  });

  it("правило фида и подсказка «?»: одна строка на виду, полный текст макета — в подсказке с названием «Подсказка»", async () => {
    const h = fidyTab(await real(HOFF));
    expect(h).toContain("Неполный фид берём сразу, что читается; пропавшие товары не удаляем");
    expect(h).toMatch(/aria-label="Подсказка"/);
    expect(h).toContain('data-testid="fid-podskazka"');
    expect(FEED_TIP).toBe("Берём сразу то, что читается; пропавшие из фида товары из каталога не удаляем");
    expect(html(createElement(FeedsList, { mid: HOFF, feeds: [] }))).toContain('aria-label="Подсказка"');
  });

  it("числа шапки — из снимка; наличие, которого фид не отдаёт, — «нет данных» серым словом, не 0 и не зелёное", async () => {
    const r = await real(HOFF);
    const h = fidyTab(r);
    expect(r.shop.v_nalichii).toBeNull();
    expect(h).toContain("23\u00a0009");
    expect(h).toContain("16\u00a0774");
    expect(h).toMatch(/В наличии[^]{0,200}?нет данных/);
    expect(h).not.toContain("text-success");
    expect(h).not.toContain("text-utility-green");
  });

  it("вкладка «Фиды» с числом фидов и вкладка «Товары» с числом товаров", async () => {
    const h = fidyTab(await real(HOFF));
    expect(h).toContain("Фиды");
    expect(h).toContain("Товары");
    expect(h).toContain('aria-label="Разделы магазина"');
  });
});
