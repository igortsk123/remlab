import path from "node:path";
import React, { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it } from "vitest";
import { fidyOtvet, magaziniOtvet, type Fid } from "@/contracts/magaziny";
import { handleFidy, handleMagaziny, type Deps } from "@/lib/admin/magaziny/handlers";
import { resetSnapshotCache } from "@/lib/admin/magaziny/snimok";
import { ITOG_COLOR } from "@/components/admin/magaziny/model";
import { asUtc, feedLines } from "@/components/admin/magaziny/feed-lines";
import { FeedPage } from "@/components/admin/magaziny/FeedView";

// Z4220, план Астры №167 (тип Б, M4, состояние fid): карточка фида в НАСТОЯЩЕЙ странице `/admin/magaziny/[shop]/fid/[feed]` показывает настоящие данные ответа ручки
// и честно пишет «нет данных» СЕРЫМ. Подписи и порядок строк — макет vozdukh/m4 (`maket-vse/sverka-en-dannye/izvlecheno.json`, фикстура Z3099).
// Данные — настоящий снимок c3 из tests/fixtures/magaziny (числа с настоящего снимка 29.12), вход владельца подставлен (как в magaziny-ruchki.test.ts).

// Компоненты проекта собираются с автоматическим JSX (Next); в vitest он классический — `React` нужен в глобальной области, иначе страница не отрисуется.
(globalThis as { React?: unknown }).React = React;

const FIX = path.join(process.cwd(), "tests/fixtures/magaziny");
const NOW = Date.parse("2026-12-29T17:00:00Z");
const admin: Deps = { isAdmin: async () => true, dir: FIX, now: NOW };
const get = (url: string) => new Request(`https://x.test${url}`);
beforeEach(() => resetSnapshotCache());

const feedOf = async (mid: string): Promise<Fid> => fidyOtvet.parse(await (await handleFidy(get("/"), mid, admin)).json()).fidy[0]!;
const pairs = (f: Fid, domain: string, nal: number | null) => feedLines(f, domain, nal).map((l) => [l.label, l.value]);
/** В числах тысячи разделены неразрывным пробелом (`num` в model.ts): в ожиданиях пишем обычный, сравниваем с неразрывным. */
const nb = (s: string): string => s.replace(/(\d) (?=\d)/g, "$1\u00a0");
const LABELS = ["Адрес", "Следующий запуск", "Файл фида", "Последний запуск", "Последний успешный", "Наличие в фиде", "Товары фида"];

describe("карточка фида: строки из настоящего ответа ручки", () => {
  it("hoff.ru (карантин): семь строк макета по порядку, значения из снимка; ничего серого нет, кроме наличия, которое фид не отдаёт", async () => {
    const f = await feedOf("900001");
    const shop = magaziniOtvet.parse(await (await handleMagaziny(get("/"), admin)).json()).magaziny.find((m) => m.id === 900001)!;
    const lines = feedLines(f, shop.domain, shop.v_nalichii);
    expect(lines.map((l) => l.label)).toEqual(LABELS);
    expect(pairs(f, shop.domain, shop.v_nalichii)).toEqual([
      ["Адрес", "hoff.ru/…"],                                                   // снимок адрес не отдаёт
      ["Следующий запуск", "30 дек, 10:40"],
      ["Файл фида", "27 845 предложений · 29 дек, 13:18"],
      ["Последний запуск", "29 дек, 11:38"],
      ["Последний успешный", "28 дек, 13:13 · 16 774"],
      ["Наличие в фиде", shop.v_nalichii === null ? "нет данных" : String(shop.v_nalichii).replace(/\B(?=(\d{3})+(?!\d))/g, " ")],
      ["Товары фида", "23 009"],
    ].map(([a, b]) => [a, nb(b!)]));
    expect(lines.filter((l) => l.muted).map((l) => l.label)).toEqual(shop.v_nalichii === null ? ["Наличие в фиде"] : []);
    expect(lines.find((l) => l.link)?.label).toBe("Товары фида");
    expect(lines.filter((l) => l.link)).toHaveLength(1);
  });

  it("успешный фид tvoydom.ru: свой адрес из снимка, последний успешный — тот же запуск", async () => {
    const f = await feedOf("99272");
    const lines = feedLines(f, "tvoydom.ru", 6861);
    expect(lines[0]).toMatchObject({ label: "Адрес", muted: false });
    expect(lines[0]!.value).toBe(f.url ?? "tvoydom.ru/…");
    expect(lines.find((l) => l.label === "Последний успешный")!.value).toBe(nb("29 дек, 11:38 · 11 727"));
    expect(lines.find((l) => l.label === "Наличие в фиде")).toMatchObject({ value: nb("6 861"), muted: false });
  });

  it("давно не обновлялся (h-f-l.ru): нет файла и успешного запуска — «нет данных» и «—» серым, но свой последний запуск показан", async () => {
    const f = await feedOf("110353");
    const lines = feedLines(f, "h-f-l.ru", 0);
    const by = Object.fromEntries(lines.map((l) => [l.label, l]));
    expect(by["Файл фида"]).toMatchObject({ value: "нет данных", muted: true });
    expect(by["Последний запуск"]).toMatchObject({ value: "3 ноя, 10:40", muted: false });
    expect(by["Последний успешный"]).toMatchObject({ value: "—", muted: true });
    expect(by["Наличие в фиде"]).toMatchObject({ value: "0", muted: false });      // ноль — это данные, а не «нет данных»
  });

  it("не запускался: «Не запускался» и «нет данных» серым, нули не подставляются", async () => {
    const f = await feedOf("777001");
    const by = Object.fromEntries(feedLines(f, "новый.ру", null).map((l) => [l.label, l]));
    expect(by["Последний запуск"]).toMatchObject({ value: "Не запускался", muted: true });
    expect(by["Наличие в фиде"]).toMatchObject({ value: "нет данных", muted: true });
    expect(by["Файл фида"]).toMatchObject({ value: "нет данных", muted: true });
  });
});

describe("страница: серое значение действительно рисуется серым", () => {
  const html = (f: Fid, nal: number | null) => renderToStaticMarkup(createElement(FeedPage, { mid: 1, domain: "a.ru", feed: f, index: 0, total: 1, nalichie: nal, now: new Date("2026-12-29T12:00:00Z") }));
  const valueClass = (h: string, text: string): string[] => [...h.matchAll(new RegExp(`<span class="([^"]*tabular-nums[^"]*)">${text}(?:<|\\s)`, "g"))].map((m) => m[1]!);

  it("не запускался: «нет данных» и «Не запускался» — text-tertiary без жирного и без text-primary", async () => {
    const h = html(await feedOf("777001"), null);
    const nd = valueClass(h, "нет данных");
    expect(nd).toHaveLength(2);                                   // файл и наличие (следующий запуск у снимка общий)
    for (const c of [...nd, ...valueClass(h, "Не запускался")]) {
      expect(c).toContain("text-tertiary");
      expect(c).not.toContain("font-semibold");
      expect(c).not.toContain("text-primary");
    }
    expect(valueClass(h, "Не запускался")).toHaveLength(1);
  });

  it("есть данные: значения жирные и основного цвета, серых нет", async () => {
    const f = await feedOf("99272");
    const h = html(f, 6861);
    expect(valueClass(h, nb("6 861"))).toHaveLength(1);
    for (const c of valueClass(h, nb("6 861"))) expect(c).toMatch(/font-semibold text-primary/);
    expect(valueClass(h, "нет данных")).toHaveLength(1);          // только файл фида: снимок файла у этого магазина не нашёл
  });
});

describe("«нет данных» — серое и не зелёное", () => {
  const base = (over: Partial<Fid>): Fid => ({
    istochnik: null, id: "1-1", url: null, zagruzhen: null, poslednij_uspeshnyj: { kogda: null, prinyato: null }, itog: "net_zapuskov", karantin: false, prinuditelno: false,
    magazin: 1, vzyato: 0, prinyato: 0, bylo: 0, raspisanie: null, sleduyushchij_start: null, fajl: null, prinyat_dostupno: false, dolya_pct: null, porog_pct: 70, tovarov: 0, istoriya: [],
    ...over,
  });

  it("каждое отсутствующее поле даёт серую строку с одним из трёх слов, а присутствующее — обычную", () => {
    const empty = feedLines(base({}), "a.ru", null);
    expect(empty.map((l) => [l.label, l.value, l.muted])).toEqual([
      ["Адрес", "a.ru/…", false],
      ["Следующий запуск", "нет данных", true],
      ["Файл фида", "нет данных", true],
      ["Последний запуск", "Не запускался", true],
      ["Последний успешный", "—", true],
      ["Наличие в фиде", "нет данных", true],
      ["Товары фида", "0", false],
    ]);
    const full = feedLines(base({
      url: "https://a.ru/f.xml", zagruzhen: "2026-12-29T06:00:00Z", sleduyushchij_start: "2026-12-30T06:00:00Z", fajl: { data_fajla: "2026-12-29T05:58:00Z", offerov: 12480, sostoyanie: "fresh" },
      poslednij_uspeshnyj: { kogda: "2026-12-28T06:00:00Z", prinyato: 16774 }, tovarov: 16774,
    }), "a.ru", 5);
    expect(full.every((l) => !l.muted)).toBe(true);
    expect(full.map((l) => l.value)).toEqual(["https://a.ru/f.xml", "30 дек, 06:00", "12 480 предложений · 29 дек, 05:58", "29 дек, 06:00", "28 дек, 06:00 · 16 774", "5", "16 774"].map(nb));
  });

  it("пустой файл фида — «пусто» обычным цветом (это данные), а не «нет данных»", () => {
    const l = feedLines(base({ fajl: { data_fajla: "2026-12-29 13:10", offerov: 0, sostoyanie: "fresh" } }), "a.ru", null).find((x) => x.label === "Файл фида")!;
    expect(l).toMatchObject({ value: "пусто · 29 дек, 13:10", muted: false });
  });

  it("метка итога фида: зелёной бывает только «Успех»; «Не запускался» и «Пусто» — серые, «Карантин» — жёлтая, «Давно не обновлялся» — красная", () => {
    expect(ITOG_COLOR).toEqual({ ok: "success", shrunk: "warning", stale: "error", empty: "gray", net_zapuskov: "gray" });
  });

  it("дата файла без пояса читается как UTC — не зависит от пояса браузера владельца", () => {
    expect(asUtc("2026-12-29 13:18")).toBe("2026-12-29T13:18:00Z");
    expect(asUtc("2026-12-29T13:18:05")).toBe("2026-12-29T13:18:05Z");
    expect(asUtc("2026-12-29T13:18:00+03:00")).toBe("2026-12-29T13:18:00+03:00");
    expect(asUtc("2026-12-29T13:18:00Z")).toBe("2026-12-29T13:18:00Z");
    const was = process.env.TZ;
    try {
      const out = new Set<string>();
      for (const tz of ["UTC", "Asia/Tokyo", "America/Los_Angeles"]) {
        process.env.TZ = tz;
        out.add(feedLines(base({ fajl: { data_fajla: "2026-12-29 13:18", offerov: 3, sostoyanie: "fresh" } }), "a.ru", null).find((x) => x.label === "Файл фида")!.value);
      }
      expect([...out]).toEqual(["3 предложений · 29 дек, 13:18"]);
    } finally {
      if (was === undefined) delete process.env.TZ; else process.env.TZ = was;
    }
  });
});
