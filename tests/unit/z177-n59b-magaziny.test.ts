import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ADMIN_ITEMS, adminItemsFor, adminSectionsFor } from "@/components/lk/menu";

// Z177-n59b: «Каталог → Магазины → магазин → Товары / Фиды» (макет v2/v3, владелец TG 656). Состояния проверяем на готовой разметке (заглушка по макету вместо ручек a14),
// правила показа — чистыми функциями; клики «строка → магазин / товар / фид» — по адресам в разметке.
(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);
const src = (f: string) => readFileSync(f, "utf8");

const M = await import("@/components/admin/magaziny/model");
const Z = await import("@/components/admin/magaziny/zaglushki");
const { ShopsList } = await import("@/components/admin/magaziny/ShopsView");
const { ProductsBody } = await import("@/components/admin/magaziny/ProductsList");
const { FeedsList, ShopPage } = await import("@/components/admin/magaziny/ShopView");
const { FeedPage, Chart } = await import("@/components/admin/magaziny/FeedView");
const { ProductPage, PathPanel, StylesPanel } = await import("@/components/admin/magaziny/ProductView");
const { PathLegend, StageRow, Stats } = await import("@/components/admin/magaziny/bits");

const noop = () => {};
const HOFF = 101;
const shops = await Z.zaglushkiApi.magaziny();
const hoff = shops.magaziny.find((m) => m.id === HOFF)!;

describe("меню «Админ»: Каталог → Магазины", () => {
  it("один пункт «Магазины» → /admin/magaziny; отдельных «Фиды» и «Товары» нет", () => {
    const items = adminItemsFor();
    expect(items.map((i) => i.label)).toContain("Магазины");
    expect(ADMIN_ITEMS.find((i) => i.label === "Магазины")?.href).toBe("/admin/magaziny");
    expect(items.map((i) => i.label)).not.toContain("Фиды");
    expect(items.map((i) => i.label)).not.toContain("Товары");
  });
  it("секции: «Админ», «Каталог» (только Магазины), справка; все пункты на месте, без повторов", () => {
    const s = adminSectionsFor();
    expect(s.map((x) => x.title)).toEqual(["Админ", "Каталог", undefined]);
    expect(s[1]?.items.map((i) => i.label)).toEqual(["Магазины"]);
    const flat = s.flatMap((x) => x.items.map((i) => i.href));
    expect(flat.sort()).toEqual(adminItemsFor().map((i) => i.href).sort());
    expect(new Set(flat).size).toBe(flat.length);
    expect(adminSectionsFor({ apiProverka: true }).flatMap((x) => x.items).map((i) => i.label)).toContain("Проверка API");
  });
  it("каркас берёт секции из menu.ts", () => {
    expect(src("components/lk/Shell.tsx")).toContain("adminSectionsFor({ apiProverka })");
  });
});

describe("правила показа", () => {
  it("число с неразрывными пробелами, рубли, прочерк", () => {
    expect(M.num(23009)).toBe("23 009");
    expect(M.rub(64990)).toBe("64 990 ₽");
    expect(M.rub(null)).toBe("—");
    expect(M.dash(null)).toBe("—");
  });
  it("время: сегодня — часы, вчера — слово, раньше — день; пусто — прочерк", () => {
    const now = new Date("2026-12-29T12:00:00Z");
    expect(M.stampOf("2026-12-29T06:10:00Z", now)).toEqual({ label: "06:10", fresh: "fresh" });
    expect(M.stampOf("2026-12-28T20:00:00Z", now)).toEqual({ label: "вчера", fresh: "stale" });
    expect(M.stampOf("2026-11-03T05:00:00Z", now)).toEqual({ label: "3 ноя", fresh: "dead" });
    expect(M.stampOf(null, now)).toEqual({ label: "—", fresh: "none" });
  });
  it("запрос списка: пустые фильтры не шлём, страница всегда", () => {
    expect(M.tovaryParams(M.toZapros(M.DEFAULT_QUERY))).toBe("page=1");
    expect(M.tovaryParams(M.toZapros({ q: " диван ", fid: "101-1", nalichie: "есть", sostoyanie: "goden", page: 3 }))).toBe("q=%D0%B4%D0%B8%D0%B2%D0%B0%D0%BD&fid=101-1&nalichie=%D0%B5%D1%81%D1%82%D1%8C&sostoyanie=goden&page=3");
  });
  it("«есть что сбрасывать» — любой фильтр, кроме страницы", () => {
    expect(M.isFiltered(M.DEFAULT_QUERY)).toBe(false);
    expect(M.isFiltered({ ...M.DEFAULT_QUERY, page: 4 })).toBe(false);
    for (const p of [{ q: "а" }, { fid: "1-1" }, { nalichie: "нет" as const }, { sostoyanie: "bad" as never }]) expect(M.isFiltered({ ...M.DEFAULT_QUERY, ...p })).toBe(true);
  });
  it("адреса: магазин, вкладка «Фиды», товар (id с подчёркиванием), фид", () => {
    expect(M.shopHref(101)).toBe("/admin/magaziny/101");
    expect(M.shopHref(101, "fidy")).toBe("/admin/magaziny/101?tab=fidy");
    expect(M.productHref(101, "101_80000001")).toBe("/admin/magaziny/101/tovar/101_80000001");
    expect(M.feedHref(103, "103-2")).toBe("/admin/magaziny/103/fid/103-2");
  });
  it("имя фида: один — «Основной», несколько — «Фид N»; «1–50 из 23 009»; только http(s)", () => {
    expect(M.feedName(0, 1)).toBe("Основной");
    expect(M.feedName(1, 2)).toBe("Фид 2");
    expect(M.rangeText(1, 50, 50, 23009)).toBe("1–50 из 23 009");
    expect(M.rangeText(1, 50, 0, 0)).toBe("0");
    expect(M.safeUrl("javascript:alert(1)")).toBeNull();
    expect(M.safeUrl("https://hoff.ru")).toBe("https://hoff.ru");
  });
  it("пять стадий по порядку, у каждого статуса значок и слово", () => {
    expect(M.STAGES).toEqual(["Выбор", "Загрузка", "Габариты", "Стили", "Модель"]);
    expect(Object.keys(M.STAGE_GLYPH).sort()).toEqual(["ne_doshel", "ne_nuzhno", "net", "ok", "zhdet"]);
    expect(M.STAGE_LEGEND.map((k) => M.STAGE_GLYPH[k]).join("")).toBe("✓✕⏳○—");
  });
  it("четыре состояния товара — подписи макета", () => {
    expect(M.SOST_ORDER.map((k) => M.SOST_LABEL[k])).toEqual(["Модель есть", "Годен", "Не годен", "Не нужна"]);
  });
});

describe("«Магазины»: список", () => {
  const h = html(createElement(ShopsList, { data: shops }));
  it("три числа в шапке; красное «Требуют внимания», когда есть что чинить", () => {
    expect(h).toContain("Товаров");
    expect(h).toContain("50 253");
    expect(h).toContain("2 506");
    expect(h).toContain("Требуют внимания");
    expect(h).toMatch(/text-error-primary[^>]*>2</);
  });
  it("строка и карточка телефона ведут на магазин; статусы тегами", () => {
    for (const m of shops.magaziny) expect(h).toContain(`href="/admin/magaziny/${m.id}"`);
    expect(h).toContain("Карантин");
    expect(h).toContain("Пусто");
    expect(h).toContain("2 фида");
    expect(h).toContain("data-row-link");
  });
  it("нет магазинов — одна фраза", () => {
    expect(html(createElement(ShopsList, { data: { ...shops, magaziny: [] } }))).toContain("Магазинов нет");
  });
  it("без «Требуют внимания» число не красное", () => {
    const ok = html(createElement(ShopsList, { data: { ...shops, itogo: { ...shops.itogo, trebuyut_vnimaniya: 0 } } }));
    expect(ok).not.toMatch(/text-error-primary[^>]*>0</);
  });
});

const page1 = Z.queryTovary(HOFF, M.DEFAULT_QUERY);
const body = (over: Partial<Parameters<typeof ProductsBody>[0]> = {}) =>
  html(createElement(ProductsBody, { mid: HOFF, data: page1, failed: false, filtered: false, rows: page1.items, onRetry: noop, onReset: noop, onPage: noop, onMore: noop, ...over }));

describe("магазин → Товары: список", () => {
  it("страница по 50 из 23 009, 461 страница; диапазон «1–50 из …»", () => {
    expect(page1.items).toHaveLength(50);
    expect(page1.naideno).toBe(23009);
    expect(page1.stranic).toBe(461);
    expect(body()).toContain("1–50 из 23 009");
  });
  it("строка ведёт на товар; на телефоне вся карточка — ссылка", () => {
    const h = body();
    for (const t of page1.items.slice(0, 7)) expect(h).toContain(`href="/admin/magaziny/${HOFF}/tovar/${t.id}"`);
    expect(h).toContain("data-row-link");
  });
  it("четыре состояния, причина и пять значков пути у каждого товара", () => {
    const h = body();
    for (const s of ["Модель есть", "Годен", "Не годен", "Не нужна"]) expect(h).toContain(s);
    expect(h).toContain("ждёт поворота +1");
    expect(h).toContain("нет в наличии");
    expect(h.match(/data-stages/g)?.length).toBe(100); // 50 строк × (ПК + телефон)
    expect(h).toContain("Загрузка: не прошёл");
  });
  it("в шапке колонки «Путь в 3D» — номера 1–5", () => {
    const h = body();
    expect(h).toContain("Путь в 3D");
    expect(h).toMatch(/title="Выбор"[^>]*>1<[\s\S]*title="Модель"[^>]*>5</);
  });
  it("нет фото — заглушка, фото есть — ленивая картинка", () => {
    const h = body();
    expect(h).toContain('loading="lazy"');
    expect(h).toContain("фото");
  });
  it("телефон: «Ещё 50», пока есть следующая страница", () => {
    expect(body()).toContain("Ещё 50");
    const last = Z.queryTovary(HOFF, { ...M.DEFAULT_QUERY, page: 461 });
    expect(body({ data: last, rows: last.items })).not.toContain("Ещё");
  });
  it("легенда: номера стадий и значки", () => {
    const h = html(createElement(PathLegend, {}));
    expect(h).toContain("1 Выбор · 2 Загрузка · 3 Габариты · 4 Стили · 5 Модель");
    expect(h).toContain("✓ прошёл · ✕ не прошёл · ⏳ в работе · ○ не дошёл · — не нужна");
  });
  it("загрузка и ошибка с «Повторить»", () => {
    expect(body({ data: null })).toContain("Загружаем товары");
    const e = body({ data: null, failed: true });
    expect(e).toContain("Повторить");
    expect(e).toContain('role="alert"');
  });
});

describe("магазин → Товары: пусто и фильтры", () => {
  it("фильтр без результата — «Ничего не найдено» и «Сбросить фильтры»", () => {
    const none = Z.queryTovary(HOFF, { ...M.DEFAULT_QUERY, q: "такого-нет" });
    expect(none.items).toHaveLength(0);
    const h = body({ data: none, rows: [], filtered: true });
    expect(h).toContain("Ничего не найдено");
    expect(h).toContain("Сбросить фильтры");
  });
  it("без фильтров и без товаров — «Товаров нет», сбрасывать нечего", () => {
    const h = body({ data: { ...page1, items: [], naideno: 0, stranic: 1 }, rows: [], filtered: false });
    expect(h).toContain("Товаров нет");
    expect(h).not.toContain("Сбросить");
  });
  it("поиск по названию и артикулу; фильтры наличия, состояния и фида работают вместе", () => {
    expect(Z.queryTovary(HOFF, { ...M.DEFAULT_QUERY, q: "монреаль" }).items.every((t) => t.nazvanie.includes("Монреаль"))).toBe(true);
    expect(Z.queryTovary(HOFF, { ...M.DEFAULT_QUERY, q: "80412311" }).naideno).toBeGreaterThan(0);
    const bad = Z.queryTovary(HOFF, { ...M.DEFAULT_QUERY, sostoyanie: "ne_goden" });
    expect(bad.items.every((t) => t.sostoyanie === "ne_goden")).toBe(true);
    const both = Z.queryTovary(HOFF, { ...M.DEFAULT_QUERY, sostoyanie: "ne_goden", nalichie: "нет" });
    expect(both.items.every((t) => t.sostoyanie === "ne_goden" && t.nalichie === "нет")).toBe(true);
    expect(both.naideno).toBeLessThan(bad.naideno);
    expect(Z.queryTovary(103, { ...M.DEFAULT_QUERY, fid: "103-2" }).items.every((t) => t.fid === "103-2")).toBe(true);
  });
});

describe("магазин: шапка, числа, вкладки", () => {
  const feeds = Z.fidy(HOFF);
  const page = (tab: "tovary" | "fidy") => html(createElement(ShopPage, { shop: hoff, feeds, tab, onTab: noop, api: Z.zaglushkiApi, ustarel: false }));
  it("имя, статус, «Сайт ↗» (новая вкладка), «‹ Магазины»", () => {
    const h = page("tovary");
    expect(h).toContain("hoff.ru");
    expect(h).toContain("Карантин");
    expect(h).toContain('href="https://hoff.ru"');
    expect(h).toContain('target="_blank"');
    expect(h).toContain('rel="noopener noreferrer"');
    expect(h).toContain('href="/admin/magaziny"');
  });
  it("четыре числа: товаров, в наличии, в 3D, не годны (красное)", () => {
    const h = page("tovary");
    for (const x of ["Товаров", "В наличии", "В 3D", "Не годны", "23 009", "16 774", "1 120", "412"]) expect(h).toContain(x);
    expect(h).toMatch(/text-error-primary[^>]*>412</);
  });
  it("две вкладки: «Товары» с числом и «Фиды» с числом", () => {
    const h = page("tovary");
    expect(h).toContain("Товары");
    expect(h).toContain("Фиды");
    expect(h).toContain('aria-label="Разделы магазина"');
  });
  it("магазин без сайта — без кнопки «Сайт»", () => {
    const h = html(createElement(ShopPage, { shop: { ...hoff, ssylka_sait: null }, feeds, tab: "tovary", onTab: noop, api: Z.zaglushkiApi, ustarel: false }));
    expect(h).not.toContain("Сайт");
  });
  it("снимок устарел — одна строка", () => {
    const h = html(createElement(ShopPage, { shop: hoff, feeds, tab: "tovary", onTab: noop, api: Z.zaglushkiApi, ustarel: true }));
    expect(h).toContain("Данные устарели");
  });
});

describe("магазин → Фиды", () => {
  it("строка фида ведёт в карточку фида; итог и принято с долей", () => {
    const h = html(createElement(FeedsList, { mid: HOFF, feeds: Z.fidy(HOFF) }));
    expect(h).toContain(`href="/admin/magaziny/${HOFF}/fid/${HOFF}-1"`);
    expect(h).toContain("Основной");
    expect(h).toContain("Карантин");
    expect(h).toContain("11 131");
    expect(h).toContain("66 %");
  });
  it("у магазина два фида — «Фид 1», «Фид 2»", () => {
    const h = html(createElement(FeedsList, { mid: 103, feeds: Z.fidy(103) }));
    expect(h).toContain("Фид 1");
    expect(h).toContain("Фид 2");
    expect(h).toContain("/admin/magaziny/103/fid/103-2");
  });
  it("фидов нет — одна фраза", () => {
    expect(html(createElement(FeedsList, { mid: HOFF, feeds: [] }))).toContain("Фидов нет");
  });
});

describe("карточка фида", () => {
  const feed = Z.fidy(HOFF)[0]!;
  const h = html(createElement(FeedPage, { mid: HOFF, domain: "hoff.ru", feed, index: 0, total: 1 }));
  it("карантин: плашка «11 131 из 16 774 (66 %) · ниже 70 %», «Принять всё равно» пока выключена", () => {
    expect(h).toContain("Основной фид");
    expect(h).toContain("11 131 из 16 774 (66 %) · ниже 70 % · каталог не тронут");
    expect(h).toMatch(/<button[^>]*disabled=""[^>]*>(<span[^>]*>)?Принять всё равно/);
  });
  it("строки: адрес, последний успешный, «Товары фида» → список этого фида", () => {
    expect(h).toContain("hoff.ru/…");
    expect(h).toContain("Последний успешный");
    expect(h).toContain(`href="/admin/magaziny/${HOFF}?fid=${HOFF}-1"`);
  });
  it("«‹ hoff.ru» ведёт на вкладку «Фиды» магазина", () => {
    expect(h).toContain(`href="/admin/magaziny/${HOFF}?tab=fidy"`);
  });
  it("график: 30 столбиков с числом в подсказке, порог — 70 % от прошлого успешного", () => {
    expect(h.match(/<li /g)?.length).toBe(30);
    expect(h).toContain("принято 11 131, карантин");
    expect(h).toContain("порог — 11 742");
  });
  it("без карантина — ни плашки, ни кнопки", () => {
    const ok = Z.fidy(102)[0]!;
    const g = html(createElement(FeedPage, { mid: 102, domain: "tvoydom.ru", feed: ok, index: 0, total: 1 }));
    expect(g).not.toContain("Принять всё равно");
    expect(g).not.toContain("каталог не тронут");
  });
  it("нет запусков — «Запусков пока нет»", () => {
    expect(html(createElement(Chart, { days: [], threshold: null }))).toContain("Запусков пока нет");
  });
});

describe("карточка товара", () => {
  const good = Z.karta(HOFF, Z.queryTovary(HOFF, M.DEFAULT_QUERY).items[0]!.id)!;
  const bad = Z.karta(HOFF, Z.queryTovary(HOFF, M.DEFAULT_QUERY).items[2]!.id)!;
  const hGood = html(createElement(ProductPage, { shopMid: HOFF, domain: "hoff.ru", t: good }));
  const hBad = html(createElement(ProductPage, { shopMid: HOFF, domain: "hoff.ru", t: bad }));
  it("как в интернет-магазине: название, цена, наличие и состояние тегами, артикул, «В магазине ↗» и «3D-модель ↗»", () => {
    for (const x of ["Диван угловой «Монреаль»", "64 990 ₽", "Есть", "Модель есть", "Артикул", "80412311", "В магазине", "3D-модель"]) expect(hGood).toContain(x);
    expect(hGood).toContain(`href="/rt/${good.id}.glb"`);
    expect(hGood).toContain(`href="${good.ssylka_sait}"`);
  });
  it("«‹ hoff.ru» — назад в магазин", () => {
    expect(hGood).toContain(`href="/admin/magaziny/${HOFF}"`);
  });
  it("фото и 3D: переключатель; нет модели — «3D» выключено с подписью «модели нет», кнопки «3D-модель» нет", () => {
    expect(hGood).toContain("Фото");
    expect(hBad).toContain("3D: модели нет");
    expect(hBad).not.toContain("3D-модель");
  });
  it("не годен: причина тегом (+1) в шапке", () => {
    expect(hBad).toContain("Не годен");
    expect(hBad).toContain("ждёт поворота +1");
  });
  it("четыре вкладки; открыта «Характеристики»: тип, габариты, фид, «В каталоге: активен»", () => {
    for (const x of ["Характеристики", "Путь в 3D", "Стили", "Наличие", "диван", "280 × 175 × 86", "активен"]) expect(hGood).toContain(x);
  });
  it("путь в 3D: годный — пять строк с подписями; негодный — пройденные одной строкой, причины тегами", () => {
    const g = html(createElement(PathPanel, { t: good }));
    for (const s of M.STAGES) expect(g).toContain(s);
    expect(g).toContain("активен, в наличии");
    const b = html(createElement(PathPanel, { t: bad }));
    expect(b).toContain("Выбор · Загрузка · Габариты · Стили");
    expect(b).toContain("ждёт поворота");
    expect(b).toContain("цвет не совпал: дуб → белый");
  });
  it("стили: шесть оценок с порогом 6,6; не оценён — «не оценён», а не «не прошёл»", () => {
    const s = html(createElement(StylesPanel, { t: good }));
    for (const x of ["современный", "минимализм", "неоклассика", "сканди", "джапанди", "лофт", "порог 6,6", "8,2", "✓ прошёл"]) expect(s).toContain(x);
    const n = html(createElement(StylesPanel, { t: { ...good, stili: null } }));
    expect(n).toContain("не оценён");
    expect(n).not.toContain("не прошёл");
  });
});

describe("мелочи", () => {
  it("значок стадии читается и без цвета: подпись «Загрузка: прошёл»", () => {
    expect(html(createElement(StageRow, { stages: [{ status: "ok" }, { status: "net" }, { status: "zhdet" }, { status: "ne_doshel" }, { status: "ne_nuzhno" }] }))).toContain('aria-label="Габариты: в работе"');
  });
  it("плитка с числами: красное — только с alert", () => {
    const h = html(createElement(Stats, { items: [{ label: "А", value: "1" }, { label: "Б", value: "2", alert: true }] }));
    expect(h.match(/text-error-primary/g)?.length).toBe(1);
  });
  it("страницы лежат в рамке «Админ» и проверяют адрес", () => {
    for (const p of ["magaziny/page.tsx", "magaziny/[shop]/page.tsx", "magaziny/[shop]/tovar/[id]/page.tsx", "magaziny/[shop]/fid/[feed]/page.tsx"]) {
      const t = src(`app/admin/(kabinet)/${p}`);
      expect(t).not.toContain("onAction");
      if (p.includes("[shop]")) expect(t).toContain("notFound()");
    }
  });
  it("на сайте — настоящие ручки, не заглушка", () => {
    for (const f of ["ShopsView", "ShopView", "FeedView", "ProductView", "ProductsList"]) expect(src(`components/admin/magaziny/${f}.tsx`)).not.toContain("zaglushki");
    expect(src("components/admin/magaziny/api.ts")).toContain("/api/admin/magaziny");
  });
});
