import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ADMIN_ITEMS, KATALOG_EXTERNAL, adminItemsFor, adminSectionsFor } from "@/components/lk/menu";

// Z177-n59b: «Каталог → Магазины → магазин → Товары / Фиды» (макет v2/v3, владелец TG 656). Состояния проверяем на готовой разметке (заглушка по макету вместо ручек a14),
// правила показа — чистыми функциями; клики «строка → магазин / товар / фид» — по адресам в разметке.
(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);
const src = (f: string) => readFileSync(f, "utf8");

const M = await import("@/components/admin/magaziny/model");
const Z = await import("@/components/admin/magaziny/zaglushki");
const { ShopsList, ShopsBody, noCatalogSnapshot } = await import("@/components/admin/magaziny/ShopsView");
const { ProductsBody } = await import("@/components/admin/magaziny/ProductsList");
const { FeedsList, ShopPage, ShopBody } = await import("@/components/admin/magaziny/ShopView");
const { ApiError, isNotFound } = await import("@/components/admin/magaziny/api");
const { FeedPage, Chart } = await import("@/components/admin/magaziny/FeedView");
const { ProductPage, ProductBody, PathPanel, StylesPanel } = await import("@/components/admin/magaziny/ProductView");
const { Freshness, PathLegend, StageRow, Stats, StatusPlashka: Z_Plashka } = await import("@/components/admin/magaziny/bits");

const P = await import("@/components/admin/magaziny/proverka");
const O = await import("@/components/admin/magaziny/ProverkaPanel");
const { ProverkaView, ProverkaPanel } = O;
const C = await import("@/contracts/magaziny");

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
  it("секции: «Админ», «Каталог» (Магазины + три страницы конвейера), справка; все пункты на месте, без повторов", () => {
    const s = adminSectionsFor();
    expect(s.map((x) => x.title)).toEqual(["Админ", "Каталог", undefined]);
    expect(s[1]?.items.map((i) => i.label)).toEqual(["Магазины", "Проверка мешей", "Проверка вырезок"]);
    const flat = s.flatMap((x) => x.items.map((i) => i.href));
    expect(flat.sort()).toEqual([...adminItemsFor().map((i) => i.href), ...KATALOG_EXTERNAL.map((i) => i.href)].sort());
    expect(new Set(flat).size).toBe(flat.length);
    expect(adminSectionsFor({ apiProverka: true }).flatMap((x) => x.items).map((i) => i.href)).toContain("/lk/api-proverka");   // по адресу, не по подписи: подпись пункта меняют (n67б: «Проверка подключения»)
  });
  it("три страницы конвейера: адреса /lab/*, новая вкладка, подпись про ключ проверяющего; не встроены", () => {
    expect(KATALOG_EXTERNAL.map((i) => i.href)).toEqual(["/lab/mesh-check", "/lab/cutout-check"]);
    for (const i of KATALOG_EXTERNAL) {
      expect(i.external).toBe(true);
      expect(i.hint).toBe("откроется с вашим ключом проверяющего");
    }
    const shell = src("components/lk/Shell.tsx");
    expect(shell).toContain('target="_blank"');
    expect(shell).toContain('rel="noopener noreferrer"');
  });
  it("каркас берёт секции из menu.ts", () => {
    expect(src("components/lk/Shell.tsx")).toContain("adminSectionsFor({ apiProverka, labOpen })");   // + labOpen: на тест-сайте /lab/* без ключа проверяющего (n59ф)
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
    expect(M.tovaryParams(M.toZapros({ q: " диван ", fid: "101-1", nalichie: "есть", sostoyanie: "goden", proverka: "all", page: 3 }))).toBe("q=%D0%B4%D0%B8%D0%B2%D0%B0%D0%BD&fid=101-1&nalichie=%D0%B5%D1%81%D1%82%D1%8C&sostoyanie=goden&page=3");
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
    // Z4606: в легенде три значка (✓ пройдено · ! замечание · · ещё нет); точные состояния — в подсказке (STAGE_WORD)
    expect(M.STAGE_LEGEND.map((k) => M.ZNACHOK[k].glyph).join("")).toBe("✓!·");
    expect((["ok", "net", "zhdet", "ne_doshel", "ne_nuzhno"] as const).map((s) => M.STAGE_GLYPH[s]).join("")).toBe("✓!···");
  });
  it("четыре состояния товара — подписи макета", () => {
    expect(M.SOST_ORDER.map((k) => M.SOST_LABEL[k])).toEqual(["Модель есть", "Годен", "Не годен", "Не нужна"]);
  });
  it("наличие, которое фид не отдаёт, — «нет данных», а не 0 (сверка c3, п. 1)", () => {
    expect(M.numOrNone(null)).toBe("нет данных");
    expect(M.numOrNone(0)).toBe("0");
    expect(M.numOrNone(6852)).toBe("6 852");
    expect(M.NAL_LABEL["?"]).toBe("Нет данных");
  });
  it("у «Модель есть» — замечание, у остальных — причина (п. 3, 6)", () => {
    expect(M.noteOf({ sostoyanie: "model_est", prichina: "x", zamechanie: "сейчас нет в наличии" })).toBe("сейчас нет в наличии");
    expect(M.noteOf({ sostoyanie: "model_est", prichina: null, zamechanie: null })).toBeNull();
    expect(M.noteOf({ sostoyanie: "ne_goden", prichina: "в архиве", zamechanie: null })).toBe("в архиве");
  });
  it("статусы магазина: Успех · Карантин · Давно не обновлялся · Не запускался · Пусто — у каждого цвет", () => {
    expect(Object.keys(M.STATUS_COLOR).sort()).toEqual(["Давно не обновлялся", "Карантин", "Не запускался", "Пусто", "Успех"]);
  });
  it("время снимка: сегодня «ЧЧ:ММ», раньше «ДД.ММ ЧЧ:ММ» (Лондон)", () => {
    const now = new Date("2026-12-29T12:00:00Z");
    expect(M.snapshotTime("2026-12-29T11:38:00Z", now)).toBe("11:38");
    expect(M.snapshotTime("2026-12-28T13:13:00Z", now)).toBe("28.12 13:13");
    expect(M.snapshotTime(null, now)).toBe("—");
  });
  it("свежесть снимка: нет файла · старше срока · свежий (часы берём из ответа ручки)", () => {
    const now = new Date("2026-12-29T12:00:00Z");
    expect(M.snapshotState(null, 3, now).kind).toBe("net");
    // срок ручки короче суток полосу не включает: снимок 3 часа назад при сроке 3 ч — ещё «Данные на …»; устарел — только старше суток (24 ч) или срока ручки, если он длиннее
    expect(M.snapshotState("2026-12-29T08:59:00Z", 3, now).kind).toBe("svezhij");
    expect(M.snapshotState("2026-12-28T12:01:00Z", 3, now).kind).toBe("svezhij");
    expect(M.snapshotState("2026-12-28T11:59:00Z", 3, now).kind).toBe("ustarel");
    expect(M.snapshotState("2026-12-28T11:59:00Z", 26, now).kind).toBe("svezhij");
    expect(M.snapshotState("2026-12-28T09:00:00Z", 26, now).kind).toBe("ustarel");
  });
});

describe("«Магазины»: список", () => {
  const h = html(createElement(ShopsList, { data: shops }));
  it("три числа в шапке; красное «Требуют внимания», когда есть что чинить", () => {
    expect(h).toContain("Товаров");
    expect(h).toContain("50 253");
    expect(h).toContain("2 663");
    expect(h).not.toContain("2 506");
    expect(h).not.toContain("В 3D");
    expect(h).toContain("Требуют внимания");
    expect(h).toMatch(/text-error-primary[^>]*>2</);
  });
  it("строка и карточка телефона ведут на магазин; статусы тегами", () => {
    for (const m of shops.magaziny) expect(h).toContain(`href="/admin/magaziny/${m.id}"`);
    expect(h).toContain("Карантин");
    expect(h).toContain("Давно не обновлялся");
    expect(h).not.toContain("2 фида"); // у divan.ru один фид (c3), «2 фида» из примера макета не рисуем
    for (const x of ["Активных", "В наличии", "Запуск", "Пусто", "нет данных"]) expect(h).toContain(x);
    expect(h).toContain("data-row-link");
  });
  it("сумма «Модель есть» по магазинам сходится с итогом, «Требуют внимания» = карантин + давно не обновлялся", () => {
    expect(shops.magaziny.reduce((a, m) => a + m.model_est, 0)).toBe(shops.itogo.model_est);
    expect(shops.magaziny.reduce((a, m) => a + m.tovarov, 0)).toBe(shops.itogo.tovarov);
    expect(shops.itogo.trebuyut_vnimaniya).toBe(2);
  });
  it("метка «Данные на …»: свежий снимок; старый — жёлтая плашка, цифры на месте; файла нет — «Снимка ещё нет»", () => {
    const now = new Date("2026-12-29T09:10:00Z");
    expect(html(createElement(ShopsList, { data: shops, now }))).toMatch(/Данные на 0[89]:\d\d/);
    const old = { ...shops, svezhest: { ...shops.svezhest, fidy: "2026-12-28T04:00:00Z" } };
    const hOld = html(createElement(ShopsList, { data: old, now }));
    expect(hOld).toContain("Данные устарели: последний снимок 28.12 04:00");
    // снимку 5 часов — полосы нет
    expect(html(createElement(ShopsList, { data: { ...shops, svezhest: { ...shops.svezhest, fidy: "2026-12-29T04:00:00Z" } }, now }))).not.toContain("Данные устарели");
    expect(hOld).toContain("50 253");
    const none = html(createElement(ShopsList, { data: { ...shops, svezhest: { ...shops.svezhest, fidy: null } }, now }));
    expect(none).toContain("Снимка ещё нет");
    expect(none).toContain("50 253");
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
  it("четыре состояния, причина и пять значков пути у каждого товара (магазин с готовыми моделями)", () => {
    const tv = Z.queryTovary(102, M.DEFAULT_QUERY);
    const h = body({ mid: 102, data: tv, rows: tv.items });
    for (const s of ["Модель есть", "Годен", "Не годен", "Не нужна"]) expect(h).toContain(s);
    expect(h).toContain("ждёт поворота +1");
    expect(h).toContain("нет габаритов");
    expect(h).toContain("нет в наличии");
    expect(h.match(/data-stages/g)?.length).toBe(100); // 50 строк × (ПК + телефон)
    expect(h).toContain("Загрузка: не прошёл");
  });
  it("у «Модель есть» под значком — замечание, а не причина; наличие «?» — «Нет данных»", () => {
    const tv = Z.queryTovary(102, M.DEFAULT_QUERY);
    const h = body({ mid: 102, data: tv, rows: tv.items });
    expect(h).toContain("сейчас нет в наличии");
    expect(h).toContain("Нет данных");
    expect(h).not.toMatch(/причина/i);
  });
  it("магазин без готовых моделей (hoff.ru, model_est = 0): в списке нет «Модель есть»", () => {
    expect(page1.items.some((t) => t.sostoyanie === "model_est")).toBe(false);
  });
  it("метка «Данные на …» над списком; товары старше 26 ч — жёлтая плашка, список на месте", () => {
    const tv = Z.queryTovary(102, M.DEFAULT_QUERY);
    expect(tv.svezhest.tovary_stale_after_h).toBe(26);
    const old = { ...tv, svezhest: { ...tv.svezhest, tovary: "2026-12-27T09:00:00Z" } };
    // метка живёт в ProductsList (клиентский, со своим состоянием), поэтому проверяем сам компонент метки на данных списка
    const f = html(createElement(Freshness, { iso: old.svezhest.tovary, staleAfterH: old.svezhest.tovary_stale_after_h, now: new Date("2026-12-29T09:00:00Z") }));
    expect(f).toContain("Данные устарели: последний снимок 27.12 09:00");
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
    // Z4606: три значка вместо пяти
    for (const word of ["пройдено", "замечание", "ещё нет"]) expect(h).toContain(word);
    expect(h.match(/data-znachok-legend=/g)).toHaveLength(3);
    for (const old of ["не прошёл", "в работе", "не дошёл", "не нужна"]) expect(h).not.toContain(old);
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
  it("каждый фильтр по отдельности и вместе: пустой итог — «Ничего не найдено» + «Сбросить фильтры»; запрос уходит с этим фильтром; сброс возвращает всё", () => {
    const q = M.DEFAULT_QUERY;
    const cases: [string, typeof M.DEFAULT_QUERY, string][] = [
      ["поиск", { ...q, q: "такого-нет" }, "q="],
      ["фид", { ...q, fid: "999-9" }, "fid=999-9"],
      ["наличие", { ...q, nalichie: "нет" }, "nalichie="],
      ["состояние", { ...q, sostoyanie: "ne_nuzhna" }, "sostoyanie=ne_nuzhna"],
      ["проверка", { ...q, proverka: "proveren" }, "status=proveren"],
      ["всё вместе", { ...q, q: "такого-нет", fid: "999-9", proverka: "ozhidaet_peredelki" }, "status=ozhidaet_peredelki"],
    ];
    for (const [name, query, param] of cases) {
      expect(M.isFiltered(query), name).toBe(true);
      expect(M.tovaryParams(M.toZapros(query)), name).toContain(param);
      const empty = { ...page1, items: [], naideno: 0, stranic: 1 };
      const h = body({ data: empty, rows: [], filtered: M.isFiltered(query) });
      expect(h, name).toContain("Ничего не найдено");
      expect(h, name).toContain("Сбросить фильтры");
      expect(h, name).not.toContain("Товаров нет");
    }
    expect(M.isFiltered(M.DEFAULT_QUERY)).toBe(false);
    expect(M.tovaryParams(M.toZapros(M.DEFAULT_QUERY))).toBe("page=1");
  });
  it("фильтр по проверке в заглушке: ни одного подходящего — пусто, а не весь магазин; у магазина без «Модель есть» статуса нет совсем", () => {
    const none = Z.queryTovary(HOFF, { ...M.DEFAULT_QUERY, proverka: "proveren" });
    expect(none.naideno).toBe(0);
    expect(none.items).toHaveLength(0);
    expect(none.vsego).toBeGreaterThan(0);
    const h = body({ data: none, rows: [], filtered: true });
    expect(h).toContain("Ничего не найдено");
  });
  it("ошибка списка при включённом фильтре: «Не загрузилось» с «Повторить», а не «Ничего не найдено»; пока грузится — «Загружаем»", () => {
    const e = body({ data: null, rows: [], failed: true, filtered: true });
    expect(e).toContain("Не загрузилось");
    expect(e).toContain("Повторить");
    expect(e).not.toContain("Ничего не найдено");
    const l = body({ data: null, rows: [], failed: false, filtered: true });
    expect(l).toContain("Загружаем");
    expect(l).not.toContain("Ничего не найдено");
  });
  it("без фильтров и без товаров — «Товаров нет», сбрасывать нечего", () => {
    const h = body({ data: { ...page1, items: [], naideno: 0, stranic: 1 }, rows: [], filtered: false });
    expect(h).toContain("Товаров нет");
    expect(h).not.toContain("Сбросить");
  });
  it("пустые состояния словами: нет товаров — что делать; ничего не найдено — как сбросить; без терминов", () => {
    const pusto = body({ data: { ...page1, items: [], naideno: 0, stranic: 1 }, rows: [], filtered: false });
    expect(pusto).toContain('data-testid="tovarov-net-podskazka"');
    expect(pusto).toContain("Фид ничего не отдал или каталог ещё не выгружался. Загляните во вкладку «Фиды».");
    const net = body({ data: { ...page1, items: [], naideno: 0, stranic: 1 }, rows: [], filtered: true });
    expect(net).toContain("По этим условиям товаров нет. Сбросьте фильтры или поменяйте поиск.");
    expect(net).toContain("Сбросить фильтры");
    for (const h of [pusto, net]) expect(h).not.toMatch(/snapshot|null|undefined|NaN|404/i);
  });
  it("нет фидов: «Фидов нет» и что это значит, правило фида остаётся", () => {
    const h = html(createElement(FeedsList, { mid: 102, feeds: [] }));
    expect(h).toContain("Фидов нет");
    expect(h).toContain("У магазина пока нет ни одного подключённого фида — выгружать нечего.");
    expect(h).toContain("fid-pravilo");
  });
  it("«Скачать список (CSV)»: ссылка с теми же фильтрами без страницы; кнопка — только владельцу (по входу), пустому списку не нужна", () => {
    expect(M.csvHref(102, M.DEFAULT_QUERY)).toBe("/api/admin/magaziny/102/tovary.csv");
    const q = { ...M.DEFAULT_QUERY, q: " диван ", fid: "f1", nalichie: "есть" as const, proverka: "ozhidaet_proverki" as const, page: 3 };
    const u = new URL(M.csvHref(102, q), "http://x");
    expect(u.pathname).toBe("/api/admin/magaziny/102/tovary.csv");
    expect([...u.searchParams.keys()].sort()).toEqual(["fid", "nalichie", "q", "status"]);
    expect(u.searchParams.get("q")).toBe("диван");
    expect(u.searchParams.get("status")).toBe("ozhidaet_proverki");
    expect(u.searchParams.has("page")).toBe(false);
    const list = src("components/admin/magaziny/ProductsList.tsx");
    expect(list).toContain("csv && data && data.naideno > 0");
    expect(list).toContain("Скачать список (CSV)");
    expect(src("app/admin/(kabinet)/magaziny/[shop]/page.tsx")).toContain('csv={rol === "vladelec"}');
    expect(src("components/admin/magaziny/ShopView.tsx")).toContain("csv={csv}");
  });
  it("поиск по названию и артикулу; фильтры наличия, состояния и фида работают вместе", () => {
    expect(Z.queryTovary(102, { ...M.DEFAULT_QUERY, q: "монреаль" }).items.every((t) => t.nazvanie.includes("Монреаль"))).toBe(true);
    expect(Z.queryTovary(102, { ...M.DEFAULT_QUERY, q: "80412311" }).naideno).toBeGreaterThan(0);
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
  const page = (tab: "tovary" | "fidy") => html(createElement(ShopPage, { shop: hoff, feeds, tab, onTab: noop, api: Z.zaglushkiApi, svezhest: shops.svezhest, now: new Date("2026-12-29T09:10:00Z") }));
  it("имя, статус, «Сайт ↗» (новая вкладка), «‹ Магазины»", () => {
    const h = page("tovary");
    expect(h).toContain("hoff.ru");
    expect(h).toContain("Карантин");
    expect(h).toContain('href="https://hoff.ru"');
    expect(h).toContain('target="_blank"');
    expect(h).toContain('rel="noopener noreferrer"');
    expect(h).toContain('href="/admin/magaziny"');
  });
  it("две строки чисел: товаров · активных · в наличии и модель есть · годен · не годен · не нужна; наличие у hoff.ru — «нет данных», не 0", () => {
    const h = page("tovary");
    for (const x of ["Товаров", "Активных", "В наличии", "Модель есть", "Годен", "Не годен", "Не нужна", "23\u00a0009", "16\u00a0774", "7\u00a0356", "15\u00a0653", "запуск ", "нет данных"]) expect(h).toContain(x);
    expect(h).not.toContain("В 3D");
  });
  it("«Не годен» без акцента — красного числа нет", () => {
    expect(page("tovary")).not.toContain("text-error-primary");
  });
  it("наличие есть — число (магазин, где фид его отдаёт)", () => {
    const tv = shops.magaziny.find((m) => m.id === 102)!;
    const h = html(createElement(ShopPage, { shop: tv, feeds: Z.fidy(102), tab: "tovary", onTab: noop, api: Z.zaglushkiApi, svezhest: shops.svezhest, now: new Date("2026-12-29T09:10:00Z") }));
    expect(h).toContain("6 852");
    expect(h).toMatch(/В наличии[^]{0,300}?6\u00a0852/);
  });
  it("метка «Данные на …»; старый снимок — жёлтая плашка, числа остаются; файла нет — «Снимка ещё нет»", () => {
    const now = new Date("2026-12-29T09:10:00Z");
    expect(page("tovary")).toMatch(/Данные на 0[89]:\d\d/);
    const old = html(createElement(ShopPage, { shop: hoff, feeds, tab: "tovary", onTab: noop, api: Z.zaglushkiApi, svezhest: { ...shops.svezhest, fidy: "2026-12-28T04:00:00Z" }, now }));
    expect(old).toContain("Данные устарели: последний снимок 28.12 04:00");
    expect(old).toContain("23 009");
    const none = html(createElement(ShopPage, { shop: hoff, feeds, tab: "tovary", onTab: noop, api: Z.zaglushkiApi, svezhest: { ...shops.svezhest, fidy: null }, now }));
    expect(none).toContain("Снимка ещё нет");
  });
  it("две вкладки: «Товары» с числом и «Фиды» с числом", () => {
    const h = page("tovary");
    expect(h).toContain("Товары");
    expect(h).toContain("Фиды");
    expect(h).toContain('aria-label="Разделы магазина"');
  });
  it("магазин без сайта — без кнопки «Сайт»", () => {
    const h = html(createElement(ShopPage, { shop: { ...hoff, ssylka_sait: null }, feeds, tab: "tovary", onTab: noop, api: Z.zaglushkiApi, svezhest: shops.svezhest, now: new Date("2026-12-29T09:10:00Z") }));
    expect(h).not.toContain("Сайт");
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
  it("у магазина один фид — серая строка «Второй фид: не подключён» (макет v5, ничего не убирать); у двух фидов её нет", async () => {
    const one = html(createElement(FeedsList, { mid: HOFF, feeds: Z.fidy(HOFF), vtorojNePodklyuchen: true }));
    expect(one).toContain("Второй фид: не подключён");
    expect(one).toContain("text-tertiary");
    const two = html(createElement(FeedsList, { mid: 103, feeds: Z.fidy(103), vtorojNePodklyuchen: false }));
    expect(two).not.toContain("Второй фид");
    // строка идёт от поля ручки, а не от числа фидов: один фид без флага — строки нет, флаг при одном фиде — есть
    expect(html(createElement(FeedsList, { mid: HOFF, feeds: Z.fidy(HOFF) }))).not.toContain("Второй фид");
    expect((await Z.zaglushkiApi.fidy(HOFF)).vtoroj_fid_ne_podklyuchen).toBe(true);
    expect((await Z.zaglushkiApi.fidy(103)).vtoroj_fid_ne_podklyuchen).toBe(false);
    expect(html(createElement(FeedsList, { mid: HOFF, feeds: [] }))).not.toContain("Второй фид");
  });
  it("фидов нет — одна фраза", () => {
    expect(html(createElement(FeedsList, { mid: HOFF, feeds: [] }))).toContain("Фидов нет");
  });
});

describe("карточка фида", () => {
  const feed = Z.fidy(HOFF)[0]!;
  const h = html(createElement(FeedPage, { mid: HOFF, domain: "hoff.ru", feed, index: 0, total: 1 }));
  it("карантин: плашка «11 131 из 16 774 (66 %) · ниже 70 %»; кнопки «Принять всё равно» и пометки «скоро» нет (владелец TG 870)", () => {
    expect(h).toContain("Основной фид");
    expect(h).toContain("11 131 из 16 774 (66 %) · ниже 70 % · каталог не тронут");
    expect(h).not.toContain("Принять всё равно");
    expect(h).not.toContain("скоро");
    expect(h).not.toContain("prinyat-hint");
  });
  it("расписание, которого конвейер не отдаёт, — «нет данных»; последний запуск виден", () => {
    expect(h).toContain("каждый день в 10:40 по Лондону");
    expect(h).toContain("break-words"); // длинное расписание переносится по строкам, не уводит страницу вбок (375 px)
    expect(h).toContain("Последний запуск");
    expect(h).toContain("Следующий запуск");
    expect(h).toContain("Файл фида");
    const none = html(createElement(FeedPage, { mid: HOFF, domain: "hoff.ru", feed: { ...feed, raspisanie: null, sleduyushchij_start: null, fajl: null }, index: 0, total: 1 }));
    expect(none).toContain("расписание: нет данных");
    expect(none).toMatch(/Следующий запуск[^]{0,200}нет данных/);
  });
  it("«Пусто» вторым тегом — по полю pusto; «Фид без магазина: пусто» над списком", () => {
    const hfl = shops.magaziny.find((m) => m.id === 106)!;
    expect(hfl.pusto).toBe(true);
    const l = html(createElement(ShopsList, { data: shops }));
    expect(l).toContain("Давно не обновлялся");
    expect(l).toContain("Фид без магазина: пусто");
  });
  it("«Фид без магазина» — без куска ключа фида; несколько фидов — «Фиды»", () => {
    const fid = "e2fccbea46aa11";
    const one = html(createElement(ShopsList, { data: { ...shops, fidy_bez_magazina: [{ fid, offerov: 0, data_fajla: null }] } }));
    expect(one).toContain("Фид без магазина: пусто");
    expect(one).not.toContain("e2fccbea");
    const two = html(createElement(ShopsList, { data: { ...shops, fidy_bez_magazina: [{ fid, offerov: 0, data_fajla: null }, { fid: "ab12cd34ef56", offerov: 1200, data_fajla: null }] } }));
    expect(two).toContain("Фиды без магазина: пусто · 1");
    expect(two).not.toContain("ab12cd34");
  });
  it("баллы стилей подписаны «сырой балл»", () => {
    const m = Z.karta(102, Z.queryTovary(102, M.DEFAULT_QUERY).items[0]!.id)!;
    expect(html(createElement(StylesPanel, { t: m }))).toContain("сырой балл");
  });
  it("метка «Данные на …» в карточке фида", () => {
    const g = html(createElement(FeedPage, { mid: HOFF, domain: "hoff.ru", feed, index: 0, total: 1, svezhest: shops.svezhest, now: new Date("2026-12-29T09:10:00Z") }));
    expect(g).toMatch(/Данные на 0[89]:\d\d/);
  });
  it("фид «Не запускался» — подпись и серый цвет, а не ошибка", () => {
    expect(M.ITOG_LABEL.net_zapuskov).toBe("Не запускался");
    expect(M.ITOG_COLOR.net_zapuskov).toBe("gray");
    expect(M.ITOG_LABEL.empty).toBe("Пусто");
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
  const good = Z.karta(102, Z.queryTovary(102, M.DEFAULT_QUERY).items[0]!.id)!;
  const bad = Z.karta(102, Z.queryTovary(102, M.DEFAULT_QUERY).items[2]!.id)!;
  const hGood = html(createElement(ProductPage, { shopMid: 102, domain: "tvoydom.ru", t: good }));
  const hBad = html(createElement(ProductPage, { shopMid: 102, domain: "tvoydom.ru", t: bad }));
  it("как в интернет-магазине: название, цена, наличие и состояние тегами, артикул, «В магазине ↗» и «3D-модель ↗»", () => {
    for (const x of ["Диван угловой «Монреаль»", "64 990 ₽", "Есть", "Модель есть", "Артикул", "80412311", "В магазине", "3D-модель"]) expect(hGood).toContain(x);
    expect(hGood).toContain(`href="/rt/${good.id}.glb"`);
    expect(hGood).toContain(`href="${good.ssylka_sait}"`);
  });
  it("«‹ tvoydom.ru» — назад в магазин", () => {
    expect(hGood).toContain(`href="/admin/magaziny/${102}"`);
  });
  it("фото и 3D: переключатель; нет модели — «3D» выключено с подписью «модели нет», кнопки «3D-модель» нет", () => {
    expect(hGood).toContain("Фото");
    expect(hBad).toContain("3D: модели нет");
    expect(hBad).not.toContain("3D-модель");
  });
  it("подпись «3D: модели нет» — под фото, не поверх него; габариты без данных — «нет данных», не тире", () => {
    expect(hBad).toContain('data-testid="net-modeli"');
    expect(hBad).not.toContain("absolute bottom-3 left-3");
    expect(html(createElement(ProductPage, { shopMid: 102, domain: "tvoydom.ru", t: { ...bad, gabarity: null } }))).toMatch(/Габариты, см[\s\S]{0,300}нет данных/);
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
    expect(n).toContain("порог 6,6");
    expect(n).toContain("нет данных");
    expect(n.match(/нет данных<\/span>/g)?.length).toBe(6);
    expect(n).not.toContain("не прошёл");
    expect(n).not.toContain("✓ прошёл");
  });
  it("«в этапе: N дн.» — число, если конвейер его отдал, иначе «нет данных»", () => {
    const w = { ...bad, put3d: bad.put3d.map((s, k) => (k === 1 ? { ...s, status: "zhdet" as const } : s)) };
    expect(html(createElement(PathPanel, { t: w }))).toContain("в этапе: нет данных");
    expect(html(createElement(PathPanel, { t: { ...w, vozrast_v_etape_dnej: 3 } }))).toContain("в этапе: 3 дн.");
  });
  it("главный стиль в «Характеристиках» — словом", () => {
    expect(hGood).toContain("современный");
  });
  it("«Модель есть» без причины: серая подпись-замечание", () => {
    const m = Z.karta(102, Z.queryTovary(102, M.DEFAULT_QUERY).items.find((t) => t.sostoyanie === "model_est")!.id)!;
    expect(m.sostoyanie).toBe("model_est");
    expect(m.prichina).toBeNull();
    const p = html(createElement(ProductPage, { shopMid: 102, domain: "tvoydom.ru", t: { ...m, zamechanie: "сейчас нет в наличии" } }));
    expect(p).toContain("Модель есть");
    expect(p).toContain("Замечание:");
    expect(p).toContain("сейчас нет в наличии");
  });
  it("огрехи ведомости (zamechaniya[]) видны на карточке, без дубля с «Замечание»", () => {
    const m = Z.karta(102, Z.queryTovary(102, M.DEFAULT_QUERY).items.find((t) => t.sostoyanie === "model_est")!.id)!;
    const p = html(createElement(ProductPage, { shopMid: 102, domain: "tvoydom.ru", t: { ...m, zamechanie: "описание устарело", zamechaniya: ["описание устарело", "ждёт оценки фото"] } }));
    expect(p).toContain('data-testid="ogrehi"');
    expect(p).toContain("ждёт оценки фото");
    expect(p.split("описание устарело").length - 1).toBe(1);
    expect(html(createElement(ProductPage, { shopMid: 102, domain: "tvoydom.ru", t: { ...m, zamechaniya: [] } }))).not.toContain('data-testid="ogrehi"');
  });
});

describe("мелочи", () => {
  it("значок стадии читается и без цвета: подпись «Габариты: в работе»", () => {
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

describe("пустые и ошибочные состояния (Z177-n97)", () => {
  const base = shops;
  const emptyShops = { ...base, magaziny: [], fidy_bez_magazina: [], itogo: { tovarov: 0, model_est: 0, model_prinyato: null, trebuyut_vnimaniya: 0 }, svezhest: { ...base.svezhest, fidy: null, tovary: null, ustarel: true } };

  it("нет снимка: «Снимка каталога ещё нет», цифры «нет данных» (не нули), «Магазинов нет» не пишем", () => {
    expect(noCatalogSnapshot(emptyShops)).toBe(true);
    const h = html(createElement(ShopsBody, { data: emptyShops, failed: false, onRetry: noop }));
    expect(h).toContain("Снимка каталога ещё нет");
    expect(h).toContain("Список появится после первой выгрузки");
    expect(h).toContain("Снимка ещё нет"); // метка свежести в шапке
    expect(h).toContain("нет данных");
    expect(h).not.toContain("Магазинов нет");
    expect(h).not.toMatch(/Товаров<\/span><span[^>]*>0</);
  });
  it("снимок есть, магазинов в нём нет — «Магазинов нет», цифры нули", () => {
    const some = { ...emptyShops, svezhest: { ...emptyShops.svezhest, fidy: base.svezhest.fidy } };
    expect(noCatalogSnapshot(some)).toBe(false);
    const h = html(createElement(ShopsBody, { data: some, failed: false, onRetry: noop }));
    expect(h).toContain("Магазинов нет");
    expect(h).not.toContain("Снимка каталога ещё нет");
  });
  it("ошибка ручки: «Не загрузилось: …» и «Повторить» на каждом экране; пока грузится — «Загружаем …»", () => {
    const fail = html(createElement(ShopsBody, { data: null, failed: true, onRetry: noop }));
    expect(fail).toContain("Не загрузилось: магазины");
    expect(fail).toContain("Повторить");
    expect(fail).toContain('role="alert"');
    const shopFail = html(createElement(ShopBody, { mid: HOFF, data: null, failed: true, onRetry: noop, tab: "tovary", onTab: noop, api: Z.zaglushkiApi }));
    expect(shopFail).toContain("Не загрузилось: магазин");
    expect(shopFail).toContain("Повторить");
    const prodFail = html(createElement(ProductBody, { mid: HOFF, data: null, failed: true, onRetry: noop }));
    expect(prodFail).toContain("Не загрузилось: товар");
    expect(html(createElement(ShopsBody, { data: null, failed: false, onRetry: noop }))).toContain("Загружаем магазины");
    expect(html(createElement(ProductBody, { mid: HOFF, data: null, failed: false, onRetry: noop }))).toContain("Загружаем товар");
  });
  it("ошибка при повторном обновлении не стирает уже загруженное: данные остаются на экране", () => {
    const h = html(createElement(ShopsBody, { data: base, failed: true, onRetry: noop }));
    expect(h).toContain("hoff.ru");
    expect(h).not.toContain("Не загрузилось");
  });
  it("404 ручки — «нет такого», а не поломка: isNotFound только для ApiError 404; заглушка отдаёт тот же ApiError", async () => {
    expect(isNotFound(new ApiError(404))).toBe(true);
    expect(isNotFound(new ApiError(500))).toBe(false);
    expect(isNotFound(new Error("404"))).toBe(false);
    await expect(Z.zaglushkiApi.tovar(HOFF, "нет-такого")).rejects.toSatisfy(isNotFound);
    const api = src("components/admin/magaziny/api.ts");
    expect(api).toContain("throw new ApiError(r.status)");
  });
  it("магазина с таким номером нет: «Магазина нет»; при отсутствии снимка — «Снимка каталога ещё нет»", () => {
    const unknown = html(createElement(ShopBody, { mid: 999999, data: { shops: base, feeds: null }, failed: false, onRetry: noop, tab: "tovary", onTab: noop, api: Z.zaglushkiApi }));
    expect(unknown).toContain("Магазина нет");
    expect(unknown).not.toContain("Снимка каталога ещё нет");
    const noSnap = html(createElement(ShopBody, { mid: HOFF, data: { shops: emptyShops, feeds: null }, failed: false, onRetry: noop, tab: "tovary", onTab: noop, api: Z.zaglushkiApi }));
    expect(noSnap).toContain("Снимка каталога ещё нет");
    expect(noSnap).not.toContain("Магазина нет");
    expect(noSnap).not.toContain("Повторить");
  });
  it("товара с таким артикулом нет (404): «Товара нет» и возврат к магазину, без «Повторить»", () => {
    const h = html(createElement(ProductBody, { mid: HOFF, data: { shops: base, card: null }, failed: false, onRetry: noop }));
    expect(h).toContain("Товара нет");
    expect(h).toContain(`href="/admin/magaziny/${HOFF}"`);
    expect(h).not.toContain("Повторить");
    const ok = html(createElement(ProductBody, { mid: 102, data: { shops: base, card: { svezhest: base.svezhest, tovar: Z.karta(102, Z.queryTovary(102, M.DEFAULT_QUERY).items[0]!.id)! } }, failed: false, onRetry: noop }));
    expect(ok).not.toContain("Товара нет");
  });
  it("магазин без товаров: страница открывается, числа 0, вкладка «Товары» — «Товаров нет», «Фиды» — «Фидов нет»", () => {
    const empty = { ...hoff, tovarov: 0, aktivnyh: 0, v_nalichii: 0, model_est: 0, ne_godny: 0, fidov: 0, pusto: true, status: "Пусто" as const, sostoyaniya: { model_est: 0, goden: 0, ne_goden: 0, ne_nuzhna: 0 } };
    const h = html(createElement(ShopPage, { shop: empty, feeds: [], tab: "tovary", onTab: noop, api: Z.zaglushkiApi, svezhest: base.svezhest }));
    expect(h).toContain("hoff.ru");
    expect(h).toContain("Пусто");
    expect(h).toContain("Товаров");
    const list = body({ data: { ...page1, items: [], naideno: 0, stranic: 1 }, rows: [], filtered: false });
    expect(list).toContain("Товаров нет");
    expect(html(createElement(FeedsList, { mid: HOFF, feeds: [] }))).toContain("Фидов нет");
    const fidTab = html(createElement(ShopPage, { shop: empty, feeds: [], tab: "fidy", onTab: noop, api: Z.zaglushkiApi, svezhest: base.svezhest }));
    expect(fidTab).toContain("Фидов нет");
    expect(fidTab).not.toContain("Второй фид");
  });
});

describe("статус проверки, кнопки владельца, «из них принято», строка про фид (Z177-n59е, владелец TG 870/872)", () => {
  const TOV = 102; // tvoydom.ru: есть «Модель есть»
  const modelItems = Z.queryTovary(TOV, M.DEFAULT_QUERY).items.filter((t) => t.sostoyanie === "model_est");
  const view = (over: Partial<Parameters<typeof ProverkaView>[0]> = {}) =>
    html(createElement(ProverkaView, { status: "ozhidaet_proverki", gk: "gk-1", rol: "vladelec", ask: null, msg: null, busy: false, onAsk: noop, onYes: noop, onNo: noop, ...over }));

  it("«Принять всё равно» нет совсем: ни кнопки, ни «скоро», ни подсказки — вместо неё одна строка про неполный фид", () => {
    const h = html(createElement(FeedPage, { mid: HOFF, domain: "hoff.ru", feed: Z.fidy(HOFF)[0]!, index: 0, total: 1 }));
    expect(h).not.toMatch(/Принять всё равно|скоро|prinyat-hint/);
    const l = html(createElement(FeedsList, { mid: HOFF, feeds: Z.fidy(HOFF) }));
    expect(l).toContain("Неполный фид берём сразу, что читается; пропавшие товары не удаляем");
    expect(l.split("Неполный фид берём сразу").length - 1).toBe(1);
    expect(html(createElement(FeedsList, { mid: HOFF, feeds: [] }))).toContain("Неполный фид берём сразу");
  });
  it("«Модель есть» — число и «из них принято»; нет данных от ручки — «нет данных», не ноль", () => {
    expect(M.prinyatoNote({ model_prinyato: 1324 })).toBe("из них принято 1 324");
    expect(M.prinyatoNote({})).toBe("из них принято нет данных");
    expect(M.prinyatoNote(null)).toBe("из них принято нет данных");
    const h = html(createElement(ShopsList, { data: shops, now: new Date() }));
    expect(h).toContain("из них принято нет данных");
    expect(html(createElement(Stats, { items: [{ label: "Модель есть", value: "2 663", note: "из них принято 1 324" }] }))).toContain("из них принято 1 324");
  });
  it("статус читается только у известных значений; пустое и мусор — «нет данных»", () => {
    expect(P.statusOf({ status_proverki: "proveren" })).toBe("proveren");
    expect(P.statusOf({ status_proverki: "что-то" as never })).toBeNull();
    expect(P.statusOf({})).toBeNull();
    expect(P.statusOf(null)).toBeNull();
  });
  it("в списке у «Модель есть» — плашка статуса; у остальных состояний плашки нет; нет данных — серая пометка", () => {
    const h = body({ data: { ...page1, items: modelItems.slice(0, 2) }, rows: modelItems.slice(0, 2) });
    expect(h).toMatch(/Ожидает проверки|Проверен/);
    const none = body({ data: { ...page1, items: [{ ...modelItems[0]!, status_proverki: null, itog: null, gk: null } as never] }, rows: [{ ...modelItems[0]!, status_proverki: null, itog: null, gk: null } as never] });
    expect(none).toContain("проверка: нет данных");
    const notModel = Z.queryTovary(TOV, M.DEFAULT_QUERY).items.filter((t) => t.sostoyanie !== "model_est").slice(0, 3);
    const h2 = body({ data: { ...page1, items: notModel }, rows: notModel });
    expect(h2).not.toMatch(/Ожидает проверки|Проверен|проверка: нет данных/);
  });
  it("фильтр по статусу: запрос и заглушка", () => {
    expect(M.tovaryParams(M.toZapros({ ...M.DEFAULT_QUERY, proverka: "ozhidaet_peredelki" }))).toContain("status=ozhidaet_peredelki");
    expect(M.tovaryParams(M.toZapros(M.DEFAULT_QUERY))).not.toContain("status=");
    expect(M.isFiltered({ ...M.DEFAULT_QUERY, proverka: "proveren" })).toBe(true);
    const w = Z.queryTovary(TOV, { ...M.DEFAULT_QUERY, proverka: "ozhidaet_proverki" });
    expect(w.items.length).toBeGreaterThan(0);
    expect(w.items.every((t) => (t as { status_proverki?: string }).status_proverki === "ozhidaet_proverki")).toBe(true);
  });
  it("кнопки: владельцу — «Проверен» и «Брак» у ожидающих проверки, «Не брак» у ожидающих переделки, у проверенных нет; сотруднику — ни одной", () => {
    const w = view({ status: "ozhidaet_proverki" });
    expect(w).toContain("Ожидает проверки");
    expect(w).toContain(">Проверен<");
    expect(w).toContain(">Брак<");
    const r = view({ status: "ozhidaet_peredelki" });
    expect(r).toContain("Ожидает переделки");
    expect(r).toContain(">Не брак<");
    expect(r).not.toContain(">Брак<");
    const ok = view({ status: "proveren" });
    expect(ok).toContain("Проверен");
    expect(ok).not.toContain("knopki-vladelca");
    for (const s of P.STATUS_ORDER) {
      const staff = view({ status: s, rol: "sotrudnik" });
      expect(staff).toContain(P.STATUS_LABEL[s]);
      expect(staff).not.toContain("knopki-vladelca");
      expect(staff).not.toMatch(/>(Брак|Не брак)<|>Проверен<\/span><\/button>/);
    }
    expect(view({ status: null })).not.toContain("knopki-vladelca");
  });
  it("подтверждение: сперва вопрос с понятной кнопкой и «Отмена» одной ширины, кнопки на время вопроса прячутся; после — сообщение без второй «Отменить»", () => {
    const q = view({ ask: "brak" });
    expect(q).toContain("Отметить «Брак»? Станет: ожидает переделки.");
    expect(q).toContain(">Отметить брак<");
    expect(q).not.toContain("Да, отметить");
    expect(q).toContain("Отмена");
    expect(q.split("sm:w-48").length - 1).toBe(2);   // обе кнопки вопроса — одной ширины
    expect(q).not.toContain("knopki-vladelca");
    expect(view({ ask: "proveren" })).toContain(">Отметить проверенным<");
    expect(view({ ask: "ne_brak", status: "ozhidaet_peredelki" })).toContain(">Снять брак<");
    const done = view({ status: "ozhidaet_peredelki", msg: { kind: "ok", text: "Отмечено: «Брак» — ожидает переделки." } });
    expect(done).toContain("Отмечено: «Брак»");
    expect(done).toContain(">Не брак<");     // откат — одна кнопка «Не брак», ссылки «Отменить» нет
    expect(done).not.toContain("Отменить");
    expect(view({ msg: { kind: "err", text: P.otmetkaOshibka("hranilishche_ne_podklyucheno", 503) } })).toContain('role="alert"');
  });
  it("ошибки отметки — по КОДУ из тела ответа, а не по числу: четыре разные причины под 409; без слова «ручка»; 503/501 — «скоро», статус прежний", () => {
    for (const code of C.otmetkaOshibkaKod.options) {
      const t = P.otmetkaOshibka(code);
      expect(t).toMatch(/Статус прежний\.$/);
      expect(t).not.toMatch(/ручк/i);
    }
    for (const st of [503, 501, 429, 404, 403, 500, null]) expect(P.otmetkaOshibka(null, st)).toMatch(/Статус прежний\.$/);
    expect(P.otmetkaOshibka("hranilishche_ne_podklyucheno", 503)).toBe("Отметка пока не сохраняется — запись ещё не готова. Статус прежний.");
    expect(P.otmetkaOshibka(null, 501)).toBe(P.otmetkaOshibka(null, 503));
    // под одним числом 409 — четыре разные фразы
    const f409 = ["net_modeli", "stale", "state_conflict", "brak_stoit"].map((c) => P.otmetkaOshibka(c as never, 409));
    expect(new Set(f409).size).toBe(4);
    expect(P.otmetkaOshibka("net_modeli", 409)).toContain("готовой моделью");
    expect(P.otmetkaOshibka("stale", 409)).toContain("Модель обновилась");
    expect(P.otmetkaOshibka("brak_stoit", 409)).toContain("снимите брак");
    expect(P.otmetkaOshibka("state_conflict", 409)).toContain("приёмке мешей");
    expect(P.otmetkaOshibka("limit", 429)).toContain("подождите");
    // число без кода не подменяет код: 409 «stale» не читается как «net_modeli»
    expect(P.otmetkaOshibka("stale", 409)).not.toContain("готовой моделью");
  });
  it("настоящая отметка — по форме запроса a11: тело {action, gk} проходит контракт otmetkaZapros; ответ a11 с itog/gk читается; отказ несёт код из тела", async () => {
    const calls: { url: string; init: RequestInit }[] = [];
    const real = globalThis.fetch;
    try {
      globalThis.fetch = (async (url: string, init: RequestInit) => {
        calls.push({ url, init });
        if (calls.length === 1) return Response.json({ ok: true, id: "m1", status_proverki: "ozhidaet_peredelki", itog: "brak", kto: "+7 ••• 12-34", kogda: "2026-12-29T20:00:00.000Z", gk: "gk-новый" });
        if (calls.length === 2) return Response.json({ error: "stale", detail: "модель обновилась" }, { status: 409 });
        if (calls.length === 3) return Response.json({ error: "hranilishche_ne_podklyucheno" }, { status: 503 });
        return new Response("<html>не json</html>", { status: 502 });
      }) as never;
      const { realApi, ApiError: AE } = await import("@/components/admin/magaziny/api");
      const r = await realApi.otmetka(102, "a/b", "brak", "gk-1");
      expect(calls[0]!.url).toBe("/api/admin/magaziny/102/tovary/a%2Fb/otmetka");
      expect(calls[0]!.init.method).toBe("POST");
      const body = JSON.parse(String(calls[0]!.init.body));
      expect(body).toEqual({ action: "brak", gk: "gk-1" });
      expect(C.otmetkaZapros.safeParse(body).success).toBe(true);        // ровно то, что ждёт ручка a11 (без gk — 400)
      expect(C.otmetkaZapros.safeParse({ action: "brak" }).success).toBe(false);
      expect(C.otmetkaOtvet.safeParse(r).success).toBe(true);
      expect([r.itog, r.gk]).toEqual(["brak", "gk-новый"]);
      const e1 = await realApi.otmetka(102, "x", "proveren", "gk-1").catch((e) => e);
      expect(e1).toBeInstanceOf(AE);
      expect([e1.status, e1.code]).toEqual([409, "stale"]);
      const e2 = await realApi.otmetka(102, "x", "proveren", "gk-1").catch((e) => e);
      expect([e2.status, e2.code]).toEqual([503, "hranilishche_ne_podklyucheno"]);
      const e3 = await realApi.otmetka(102, "x", "proveren", "gk-1").catch((e) => e);
      expect([e3.status, e3.code]).toEqual([502, null]);      // тело не JSON — кода нет, остаётся число
      expect(new ApiError(503).code).toBeNull();
    } finally {
      globalThis.fetch = real;
    }
  });
  it("без ключа модели (gk пуст — товара нет в приёмке мешей) кнопок владельца нет, вместо них одна строка; с ключом — кнопки", () => {
    const bez = view({ gk: null });
    expect(bez).not.toContain("knopki-vladelca");
    expect(bez).toContain("нет в приёмке мешей");
    expect(view({ gk: null, rol: "sotrudnik" })).not.toContain("нет в приёмке мешей");   // сотруднику строка ни к чему
    expect(view({ status: "proveren", gk: null })).not.toContain("нет в приёмке мешей");    // кнопок и так нет
    expect(view()).toContain("knopki-vladelca");
    // карточка заглушки: у «Модель есть» ключ есть и доходит до панели
    const m = Z.karta(TOV, modelItems[0]!.id)!;
    expect(m.gk).toBe(`gk-${m.id}`);
    expect(html(createElement(ProverkaPanel, { mid: TOV, id: m.id, status: "ozhidaet_proverki", gk: null, rol: "vladelec" }))).not.toContain("knopki-vladelca");
    expect(html(createElement(ProverkaPanel, { mid: TOV, id: m.id, status: "ozhidaet_proverki", gk: m.gk, rol: "vladelec" }))).toContain("knopki-vladelca");
  });
  it("нажатие шлёт gk из карточки; ответ a11 обновляет статус, итог и ключ; stale → фраза «Модель обновилась» + карточка перечитана, свежий ключ", async () => {
    const sent: { action: string; gk: string }[] = [];
    let reads = 0;
    const fresh = { ...Z.karta(TOV, modelItems[0]!.id)!, gk: "gk-свежий", itog: "ozhidaet" as const, status_proverki: "ozhidaet_proverki" as const };
    const api = {
      ...Z.zaglushkiApi,
      otmetka: async (_m: number, id: string, action: "proveren" | "brak" | "ne_brak", gk: string) => {
        sent.push({ action, gk });
        if (gk !== "gk-свежий" && sent.length === 2) throw new ApiError(409, "stale");
        return { ok: true as const, id, status_proverki: "ozhidaet_peredelki" as const, itog: "brak" as const, kto: null, kogda: null, gk };
      },
      tovar: async () => { reads++; return { svezhest: (await Z.zaglushkiApi.tovar(TOV, fresh.id)).svezhest, tovar: fresh }; },
    };
    const bylo = { status: "ozhidaet_proverki" as const, itog: "ozhidaet" as const };
    const ok = await O.otmetit(api, TOV, fresh.id, "brak", "gk-старый", bylo);
    expect(sent[0]).toEqual({ action: "brak", gk: "gk-старый" });
    expect([ok.status, ok.itog, ok.gk]).toEqual(["ozhidaet_peredelki", "brak", "gk-старый"]);
    expect(ok.msg).toEqual({ kind: "ok", text: "Отмечено: «Брак» — ожидает переделки." });
    expect(reads).toBe(0);
    const st = await O.otmetit(api, TOV, fresh.id, "brak", "gk-старый", bylo);
    expect(reads).toBe(1);
    expect(st.gk).toBe("gk-свежий");                       // следующее нажатие пойдёт с новым ключом
    expect([st.status, st.itog]).toEqual(["ozhidaet_proverki", "ozhidaet"]);
    expect(st.msg).toEqual({ kind: "err", text: P.otmetkaOshibka("stale", 409) });
    const again = await O.otmetit(api, TOV, fresh.id, "brak", st.gk!, bylo);
    expect(sent[2]).toEqual({ action: "brak", gk: "gk-свежий" });
    expect(again.msg?.kind).toBe("ok");
  });
  it("окно «Брак»: поле «Что не так (по желанию)» — обычное поле дизайн-системы, до 300 символов; в окнах «Проверен» и «Не брак» поля нет", () => {
    const brak = view({ ask: "brak" });
    expect(brak).toContain('data-testid="chto-ne-tak"');
    expect(brak).toContain("Что не так (по желанию)");
    expect(brak).toContain("<textarea");
    expect(brak).toContain('maxLength="300"');
    expect(brak).toMatch(/Не больше 300 символов/);
    expect(brak).toContain(">Отметить брак<");
    expect(view({ ask: "proveren" })).not.toContain("chto-ne-tak");
    expect(view({ ask: "ne_brak", status: "ozhidaet_peredelki" })).not.toContain("chto-ne-tak");
    expect(view()).not.toContain("chto-ne-tak");
    expect(view({ ask: "brak", comment: "x".repeat(250) })).toContain("250/300");
    expect(P.COMMENT_MAX).toBe(300);
    expect(P.kommentarOf("  кривые ножки ")).toBe("кривые ножки");
    expect(P.kommentarOf("   ")).toBeUndefined();
    expect(P.kommentarOf(null)).toBeUndefined();
    expect(P.kommentarOf("я".repeat(400))!.length).toBe(300);
  });
  it("«Что не так» уходит в POST как comment только при браке и только непустое; без текста поля в теле нет", async () => {
    const calls: unknown[] = [];
    const real = globalThis.fetch;
    try {
      globalThis.fetch = (async (_u: string, init: RequestInit) => {
        calls.push(JSON.parse(String(init.body)));
        return Response.json({ ok: true, id: "m1", status_proverki: "ozhidaet_peredelki", itog: "brak", kto: null, kogda: null, gk: "gk-1" });
      }) as never;
      const { realApi } = await import("@/components/admin/magaziny/api");
      await realApi.otmetka(102, "x", "brak", "gk-1", "кривые ножки");
      await realApi.otmetka(102, "x", "brak", "gk-1");
      await realApi.otmetka(102, "x", "brak", "gk-1", "");
      expect(calls).toEqual([{ action: "brak", gk: "gk-1", comment: "кривые ножки" }, { action: "brak", gk: "gk-1" }, { action: "brak", gk: "gk-1" }]);
      expect(C.otmetkaZapros.safeParse(calls[0]).success).toBe(true);
    } finally {
      globalThis.fetch = real;
    }
    const got: (string | undefined)[] = [];
    const api = { ...Z.zaglushkiApi, otmetka: async (_m: number, id: string, _a: "proveren" | "brak" | "ne_brak", gk: string, comment?: string) => { got.push(comment); return { ok: true as const, id, status_proverki: "ozhidaet_peredelki" as const, itog: "brak" as const, kto: null, kogda: null, gk }; } };
    const bylo = { status: "ozhidaet_proverki" as const, itog: "ozhidaet" as const };
    await O.otmetit(api, TOV, "x", "brak", "gk-1", bylo, "  не тот цвет  ");
    await O.otmetit(api, TOV, "x", "brak", "gk-1", bylo, "   ");
    await O.otmetit(api, TOV, "x", "proveren", "gk-1", bylo, "лишнее");      // комментарий только к браку
    await O.otmetit(api, TOV, "x", "ne_brak", "gk-1", bylo, "лишнее");
    expect(got).toEqual(["не тот цвет", undefined, undefined, undefined]);
  });
  it("отказ другим кодом оставляет статус и ключ прежними и пишет фразу по коду", async () => {
    const mk = (code: "brak_stoit" | "net_modeli" | "limit") => ({
      ...Z.zaglushkiApi,
      otmetka: async () => { throw new ApiError(code === "limit" ? 429 : 409, code); },
    });
    const bylo = { status: "proveren" as const, itog: "proveren" as const };
    for (const code of ["brak_stoit", "net_modeli", "limit"] as const) {
      const r = await O.otmetit(mk(code), TOV, "x", "proveren", "gk-1", bylo);
      expect([r.status, r.itog, r.gk]).toEqual(["proveren", "proveren", "gk-1"]);
      expect(r.msg).toEqual({ kind: "err", text: P.otmetkaOshibka(code, code === "limit" ? 429 : 409) });
    }
  });
  it("заглушка отметки — как ручка a11: «Брак» → ждёт переделки → «Не брак» (в трёх статусах — проверен) → «Брак» снова; третий брак — замена; «Не брак» у не-брака ничего не меняет; чужое состояние — 404", async () => {
    const ts = modelItems.filter((x) => (x as { status_proverki?: string }).status_proverki === "ozhidaet_proverki");
    const t = ts[0]!;
    const b = await Z.zaglushkiApi.otmetka(TOV, t.id, "brak", t.gk ?? "gk");
    expect(b.status_proverki).toBe("ozhidaet_peredelki");
    expect(P.itogOf(b)).toBe("brak");
    const nb = await Z.zaglushkiApi.otmetka(TOV, t.id, "ne_brak", t.gk ?? "gk");
    expect([nb.status_proverki, P.itogOf(nb)]).toEqual(["proveren", "ne_brak"]);
    expect(P.itogOf(await Z.zaglushkiApi.otmetka(TOV, t.id, "ne_brak", t.gk ?? "gk"))).toBe("ne_brak");
    expect(P.itogOf(await Z.zaglushkiApi.otmetka(TOV, t.id, "brak", t.gk ?? "gk"))).toBe("brak");
    await Z.zaglushkiApi.otmetka(TOV, t.id, "ne_brak", t.gk ?? "gk");
    expect(P.itogOf(await Z.zaglushkiApi.otmetka(TOV, t.id, "brak", t.gk ?? "gk"))).toBe("zamena");
    const u = ts[1]!;
    expect((await Z.zaglushkiApi.otmetka(TOV, u.id, "proveren", u.gk ?? "gk")).status_proverki).toBe("proveren");
    const nm = Z.queryTovary(TOV, M.DEFAULT_QUERY).items.find((x) => x.sostoyanie === "ne_goden")!;
    await expect(Z.zaglushkiApi.otmetka(TOV, nm.id, "proveren", nm.gk ?? "gk")).rejects.toThrow("404");
  });
  it("итог из пяти (договор с a11): плашки «Ожидает замены» и «Не брак», кнопки по итогу, итог читается из ответа и из товара, нет поля — из трёх статусов", () => {
    expect(P.ITOG_LABEL).toEqual({ ozhidaet: "Ожидает проверки", proveren: "Проверен", brak: "Ожидает переделки", ne_brak: "Не брак", zamena: "Ожидает замены" });
    expect(P.itogOf({ itog: "zamena", status_proverki: "ozhidaet_peredelki" })).toBe("zamena");
    expect(P.itogOf({ status_proverki: "ozhidaet_peredelki" })).toBe("brak");
    expect(P.itogOf({ itog: "мусор" as never, status_proverki: "proveren" })).toBe("proveren");
    expect(P.itogOf({})).toBeNull();
    const z = view({ status: "ozhidaet_peredelki", itog: "zamena" });
    expect(z).toContain("Ожидает замены");
    expect(z).not.toContain("knopki-vladelca");
    const n = view({ status: "proveren", itog: "ne_brak" });
    expect(n).toMatch(/status-proverki.*?Не брак/s);   // плашка
    expect(n).toContain(">Брак<");                  // повторный брак — кнопкой
    expect(n).not.toContain(">Проверен<</span></button>");
    expect(view({ status: "proveren", itog: "ne_brak", rol: "sotrudnik" })).not.toContain("knopki-vladelca");
    expect(view({ status: "ozhidaet_peredelki" })).toContain("Ожидает переделки");
    expect(view({ ask: "brak", status: "proveren", itog: "ne_brak" })).toContain("ожидает переделки или замены");
    expect(view({ ask: "brak" })).toContain("Станет: ожидает переделки.");
    const p = html(createElement(Z_Plashka, { status: "ozhidaet_peredelki", itog: "zamena" }));
    expect(p).toContain("Ожидает замены");
  });
  it("список с фильтром статуса показывает числа по фильтру (naideno), а не по всему магазину", () => {
    const six = modelItems.slice(0, 6);
    const h = body({ data: { ...page1, items: six, naideno: 6, vsego: 9975, stranic: 1 }, rows: six });
    expect(h).toContain("1–6 из 6");
    expect(h).not.toContain("9 975");
  });
  it("карточка: у «Модель есть» — плашка и панель владельца; у «Не годен» панели нет; сотруднику кнопок нет", () => {
    const m = Z.karta(TOV, modelItems[0]!.id)!;
    const owner = html(createElement(ProductPage, { shopMid: TOV, domain: "tvoydom.ru", t: m, rol: "vladelec" }));
    expect(owner).toContain('data-testid="proverka"');
    expect(owner).toMatch(/Ожидает проверки|Проверен|Ожидает переделки|Не брак|Ожидает замены/);   // заглушка помнит отметки соседних тестов
    const staff = html(createElement(ProductPage, { shopMid: TOV, domain: "tvoydom.ru", t: m }));
    expect(staff).toContain('data-testid="proverka"');
    expect(staff).not.toContain("knopki-vladelca");
    const bad = Z.karta(TOV, Z.queryTovary(TOV, M.DEFAULT_QUERY).items.find((x) => x.sostoyanie === "ne_goden")!.id)!;
    expect(html(createElement(ProductPage, { shopMid: TOV, domain: "tvoydom.ru", t: bad, rol: "vladelec" }))).not.toContain('data-testid="proverka"');
  });
  it("страница товара: роль по входу, не зашита — владельцу кнопки, сотруднику плашка без кнопок; панель без состояния рендерится", async () => {
    const page = src("app/admin/(kabinet)/magaziny/[shop]/tovar/[id]/page.tsx");
    expect(page).not.toContain('rol="vladelec"');
    expect(page).toContain("rolOfCookie(");
    expect(page).toContain("isOwnerRequest");
    const { rolOfCookie } = await import("@/components/admin/magaziny/rol");
    const seen: (string | null)[] = [];
    const owner = (req: Request) => { seen.push(req.headers.get("cookie")); return req.headers.get("cookie") === "vladelec=1"; };
    expect(rolOfCookie("vladelec=1", owner)).toBe("vladelec");
    expect(rolOfCookie("sotrudnik=1", owner)).toBe("sotrudnik");
    expect(rolOfCookie(null, owner)).toBe("sotrudnik");        // нет cookie — не владелец
    expect(rolOfCookie("", () => false)).toBe("sotrudnik");
    expect(seen).toEqual(["vladelec=1", "sotrudnik=1", null]);
    // настоящий допуск без переменных окружения: владельца нет → сотрудник
    const { isOwnerRequest } = await import("@/lib/admin/owner");
    expect(rolOfCookie("remlab_admin=x", (r) => isOwnerRequest(r, Date.now(), {} as NodeJS.ProcessEnv))).toBe("sotrudnik");
    const sotr = html(createElement(ProverkaView, { status: "ozhidaet_proverki", gk: "gk-1", rol: rolOfCookie(null, () => false), ask: null, msg: null, busy: false, onAsk: noop, onYes: noop, onNo: noop }));
    expect(sotr).not.toContain("knopki-vladelca");
    expect(html(createElement(ProverkaPanel, { mid: TOV, id: "x", status: "ozhidaet_proverki", rol: "vladelec" }))).toContain("Ожидает проверки");
  });
});

describe("телефон 375: цели нажатия и фильтры (замечания c5 п.2, 29.12)", () => {
  const TOV = 102;
  const now = new Date("2026-12-29T09:10:00Z");
  const shopHtml = html(createElement(ShopPage, { shop: hoff, feeds: Z.fidy(HOFF), tab: "tovary", onTab: noop, api: Z.zaglushkiApi, svezhest: shops.svezhest, now }));
  it("вкладки «Товары»/«Фиды» и ссылка «Магазины» на телефоне не ниже 44 px (min-h-11), на ПК прежние", () => {
    expect(shopHtml).toContain("[&amp;_[role=tab]]:min-h-11");
    expect(shopHtml).toContain("md:[&amp;_[role=tab]]:min-h-0");
    expect(shopHtml).toMatch(/min-h-11 w-fit md:min-h-0/);
    const prod = html(createElement(ProductPage, { shopMid: TOV, domain: "tvoydom.ru", t: Z.karta(TOV, Z.queryTovary(TOV, M.DEFAULT_QUERY).items.filter((t) => t.sostoyanie === "model_est")[0]!.id)! }));
    expect(prod).toContain("[&amp;_[role=tab]]:min-h-11");
  });
  it("три списка фильтров на телефоне — одним столбцом, одной ширины (не сетка 2+1); на ПК — в ряд", () => {
    expect(shopHtml).not.toContain("grid-cols-2 gap-3 md:flex");
    expect(shopHtml).toContain("flex flex-col gap-3 md:flex-row md:flex-wrap");
    for (const l of ["Фид", "Наличие", "Проверка"]) expect(shopHtml).toContain(`aria-label="${l}"`);
  });
  it("левое меню: значок не сжимается, длинное название переносится по словам (d1: «Инструкция для программиста» в 2 строки на 1280) — у пункта есть отступ сверху и снизу, ширина меню прежняя", () => {
    const sh = src("components/lk/Shell.tsx");
    expect(sh).toContain('className={cx("size-5 shrink-0"');
    expect(sh).toContain('<span className="min-w-0">{it.label}</span>');
    expect(sh.split("px-3 py-1.5 text-sm font-semibold").length - 1).toBe(2);
    expect(sh).toContain("w-70 shrink-0 border-r");   // ширину меню не трогаем: длинная подпись переносится, содержимое не сужается
  });
  it("название товара в таблице не режется молча: до двух строк, полное — в подсказке (title)", () => {
    const h = body({});
    expect(h).toContain("line-clamp-2");
    expect(h).toContain(`title="${page1.items[0]!.nazvanie.replace(/&/g, "&amp;")}"`);
  });
});
