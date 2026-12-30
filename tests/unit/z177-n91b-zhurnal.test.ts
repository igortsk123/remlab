// Z177-n91б п.1: вкладка «Журнал» страницы партнёра — ручка a14 по точному id (не поиск по имени), «кто = null» → «—», пустое по виду.
import { readFileSync } from "node:fs";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

(globalThis as { React?: unknown }).React = React;
const { ZhurnalSpisok, PartnerZhurnal, ZHURNAL_ZACHEM, zhurnalUrl, ktoOf } = await import("@/components/lk/PartnerZhurnal");
type Otvet = Parameters<typeof ZhurnalSpisok>[0]["data"];

const noop = () => {};
const DATA: Otvet = {
  items: [
    { id: 11, kogda: "2026-12-29T17:05:00Z", kto: "+7 999 ***-**-02", chto: "Счёт", vid: "nastrojki", podrobno: "1834 · 6" },
    { id: 10, kogda: "2026-12-29T16:00:00Z", kto: null, chto: "Просмотр", vid: "prosmotry", podrobno: "5yTOqf" },
    { id: 9, kogda: "2026-12-29T15:00:00Z", kto: "админ", chto: "Начисление", vid: "nastrojki", podrobno: null },
  ],
  total: 3, page: 1, pages: 1,
};
const html = (d: Otvet, vid: "vse" | "nastrojki" | "prosmotry" = "vse") => renderToStaticMarkup(createElement(ZhurnalSpisok, { data: d, vid, onVid: noop, onPage: noop }));

describe("вкладка «Журнал» — ручка партнёра по id", () => {
  it("адрес — /api/admin/zhurnal с точным partner_id, видом и страницей; id кодируется", () => {
    expect(zhurnalUrl("test-n3", "vse", 1)).toBe("/api/admin/zhurnal?partner_id=test-n3&vid=vse&page=1");
    expect(zhurnalUrl("a b&c", "prosmotry", 2)).toBe("/api/admin/zhurnal?partner_id=a%20b%26c&vid=prosmotry&page=2");
    const src = readFileSync("components/lk/PartnerZhurnal.tsx", "utf8");
    expect(src).not.toContain("/api/admin/views");
    expect(readFileSync("components/lk/PartnerPage.tsx", "utf8")).toContain("<PartnerZhurnal key={p.id} partnerId={p.id} />");
  });
  it("строки: кто как отдала ручка (маска телефона не раскрывается), null → «—», подробно null → «—»", () => {
    const h = html(DATA);
    expect(h).toContain("+7 999 ***-**-02");
    expect(h).toContain("1834 · 6");
    expect(h).toContain("5yTOqf");
    expect(ktoOf(DATA.items[1]!)).toBe("—");
    expect(ktoOf({ ...DATA.items[0]!, kto: "  " })).toBe("—");
    expect(h).toContain("Показано 1–3 из 3");
    for (const c of ["Когда", "Кто", "Что", "Подробно"]) expect(h).toContain(`>${c}<`);
  });
  it("переключатель «Всё · Настройки · Просмотры»", () => {
    const h = html(DATA);
    for (const v of ["Всё", "Настройки", "Просмотры"]) expect(h).toContain(`>${v}<`);
  });
  it("пусто — своя фраза для каждого вида, без таблицы", () => {
    const e = { items: [], total: 0, page: 1, pages: 0 };
    const a = html(e, "vse"), n = html(e, "nastrojki"), p = html(e, "prosmotry");
    expect(a).toContain('data-testid="zhurnal-pusto"');
    expect(a).not.toContain("<table");
    expect(new Set([a, n, p]).size).toBe(3);
    expect(p).toContain("ещё никто не открывал");
  });
  it("заголовок «Журнал» и «зачем» под ним; до ответа — «Загружаем журнал…»", () => {
    const h = renderToStaticMarkup(createElement(PartnerZhurnal, { partnerId: "x" }));
    expect(h).toContain(">Журнал<");
    expect(h).toContain(ZHURNAL_ZACHEM);
    expect(h).toContain("Загружаем журнал");
  });
});
