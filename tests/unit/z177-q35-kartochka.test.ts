import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

// Z177-q35: карточка товара «Каталог → Магазины» по макету n59 v4 (кадры блоков 10–13): полоса миниатюр, «Показать все», значки пути сверху, свёртка пройденных стадий
// в любом месте пути, «Модель не допущена», «в этапе» справа, «Главный стиль» на вкладке «Стили», «Нет в наличии». Разметка — готовая (renderToStaticMarkup), правила — чистые функции.
(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);

const M = await import("@/components/admin/magaziny/model");
const Z = await import("@/components/admin/magaziny/zaglushki");
const V = await import("@/components/admin/magaziny/ProductView");

const items = Z.queryTovary(102, M.DEFAULT_QUERY).items;
const good = Z.karta(102, items[0]!.id)!;
const bad = Z.karta(102, items[2]!.id)!;
type Karta = typeof good;
const withStages = (t: Karta, statuses: readonly string[]): Karta => ({ ...t, put3d: t.put3d.map((s, i) => ({ ...s, status: statuses[i] as Karta["put3d"][number]["status"], tekst: null })) });
const OK5 = ["ok", "ok", "ok", "ok", "ok"];

describe("Z177-q35: путь в 3D", () => {
  it("все пять пройдены — пять строк с подписями, без свёртки; сверху «Путь в 3D» и пять значков", () => {
    const p = html(createElement(V.PathPanel, { t: withStages({ ...good, gabarity: { w: 280, d: 175, h: 86 }, stil: "sovremennyj", nalichie: "есть", status_kataloga: "active" }, OK5) }));
    for (const s of M.STAGES) expect(p).toContain(s);
    expect(p).not.toContain(" · Загрузка");
    expect(p).toContain("Путь в 3D");
    expect(p.match(/data-stages/g)?.length).toBe(1);
    for (const x of ["активен, в наличии", "фото живое", "280 × 175 × 86", "главный: современный", "допущена"]) expect(p).toContain(x);
  });
  it("не прошла «Выбор» (блок 12): она отдельно, остальные четыре — одной строкой, подпись про наличие и «в этапе» справа", () => {
    const t = withStages(good, ["net", "ok", "ok", "ok", "ok"]);
    const p = html(createElement(V.PathPanel, { t: { ...t, put3d: t.put3d.map((s, i) => (i === 0 ? { ...s, tekst: "сейчас нет в наличии" } : s)) } }));
    expect(p).toContain("Загрузка · Габариты · Стили · Модель");
    expect(p).toContain("сейчас нет в наличии");
    expect(p).toContain("в этапе: нет данных");
    expect(p).toContain("sm:justify-between");
  });
  it("не прошла «Модель» (блок 13): «Модель не допущена» с причинами, четыре пройденных — одной строкой", () => {
    const p = html(createElement(V.PathPanel, { t: withStages(bad, ["ok", "ok", "ok", "ok", "net"]) }));
    expect(p).toContain("Выбор · Загрузка · Габариты · Стили");
    expect(p).toContain("Модель не допущена");
    expect(p).toContain("ждёт поворота");
  });
  it("одна пройденная между непройденными не сворачивается (только две и больше подряд)", () => {
    const p = html(createElement(V.PathPanel, { t: withStages(bad, ["net", "ok", "net", "ok", "ok"]) }));
    expect(p).toContain("Загрузка");
    expect(p).not.toContain("Загрузка ·");
    expect(p).toContain("Стили · Модель");
  });
  it("«ждёт» вместо «не прошла»: название «Модель» без «не допущена»", () => {
    const p = html(createElement(V.PathPanel, { t: withStages(bad, ["ok", "ok", "ok", "ok", "zhdet"]) }));
    expect(p).not.toContain("не допущена");
  });
  it("stageNote: подпись конвейера важнее выдуманной; у непройденной без текста — пусто; габаритов нет — пусто, не «нет данных»", () => {
    const t = withStages(good, OK5);
    const own = { ...t, put3d: t.put3d.map((s, i) => (i === 1 ? { ...s, tekst: "фото живое, 12.12" } : s)) };
    expect(V.stageNote(own, 1)).toBe("фото живое, 12.12");
    expect(V.stageNote(withStages(good, ["net", "ok", "ok", "ok", "ok"]), 0)).toBeNull();
    expect(V.stageNote({ ...t, gabarity: null }, 2)).toBeNull();
    expect(V.stageNote({ ...t, stil: null }, 3)).toBeNull();
  });
});

describe("Z177-q35: шапка карточки и вкладки", () => {
  it("полоса миниатюр: фото всегда; «3D» — только если модель есть; кнопки подписаны", () => {
    const withModel = html(createElement(V.ProductPage, { shopMid: 102, domain: "x.ru", t: { ...good, ssylka_3d: "/m/1.glb" } }));
    const noModel = html(createElement(V.ProductPage, { shopMid: 102, domain: "x.ru", t: { ...bad, ssylka_3d: null } }));
    expect(withModel).toContain('data-testid="miniatyury"');
    expect(withModel).toContain('aria-label="Показать фото"');
    expect(withModel).toContain('aria-label="Показать 3D"');
    expect(noModel).toContain('aria-label="Показать фото"');
    expect(noModel).not.toContain('aria-label="Показать 3D"');
  });
  it("«Показать все» под характеристиками, дополнительные строки скрыты до нажатия", () => {
    const c = html(createElement(V.Characteristics, { t: good }));
    expect(c).toContain("Показать все");
    expect(c).toContain('aria-expanded="false"');
    expect(c).not.toContain("harakteristiki-vse");
    const more = html(createElement(V.ExtraLines, { t: { ...good, etap: 10, kod: "on_site" } }));
    expect(more).toContain("10 из 10");
    expect(more).toContain("on_site");
    const none = html(createElement(V.ExtraLines, { t: { ...good, etap: null, kod: null } }));
    expect(none.match(/нет данных/g)?.length).toBe(2);
  });
  it("вкладка «Стили»: «Главный стиль» сверху; не оценён — словами, шесть «нет данных» не меняются", () => {
    const s = html(createElement(V.StylesPanel, { t: { ...good, stil: "sovremennyj" } }));
    expect(s).toContain('data-testid="glavnyj-stil"');
    expect(s).toMatch(/Главный стиль[\s\S]{0,200}современный/);
    const n = html(createElement(V.StylesPanel, { t: { ...good, stil: null, stili: null } }));
    expect(n).toContain("не оценён");
    expect(n.match(/нет данных<\/span>/g)?.length).toBe(6);
  });
  it("нет в наличии — «Нет в наличии» целиком; есть — «Есть»; не проверено — «Нет данных»", () => {
    const h = (nalichie: "есть" | "нет" | "?") => html(createElement(V.ProductPage, { shopMid: 102, domain: "x.ru", t: { ...good, nalichie } }));
    expect(h("нет")).toContain("Нет в наличии");
    expect(h("есть")).not.toContain("Нет в наличии");
    expect(h("?")).toContain("Нет данных");
  });
});
