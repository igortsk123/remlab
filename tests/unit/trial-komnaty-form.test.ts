import { describe, expect, it } from "vitest";

import type { TrialKomnatyDoc } from "@/contracts/trial";
import { buildPravki, initialValues, readNum, showNum } from "@/lib/trial/komnaty-form";
import { scrubParams, scrubText } from "@/lib/trial/trace-scrub";

// Экран Э2 (план try-skvoznoy-02, С1): числа клеток, журнал правок «было → стало» для «Далее»; вырезка ключей в записи шагов.
const cell = (v: number | null, yellow = false) => ({ v, yellow, why: yellow ? "нет на плане" : null, src: v === null ? null : ("plan" as const) });
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cell(3.2), shirina: cell(null, true), ploshchad: cell(9.8) } }],
  total: { name: "Общая площадь", cell: cell(41, true), living: null }, asks: [],
} as unknown as TrialKomnatyDoc;
const T = "2026-11-29T10:00:00.000Z";

describe("таблица комнат: числа", () => {
  it("показ: запятая по-русски, до сотых, пусто без числа", () => {
    expect(showNum(3.2, "ru")).toBe("3,2");
    expect(showNum(3.256, "en")).toBe("3.26");
    expect(showNum(null, "ru")).toBe("");
  });
  it("ввод: запятая и точка, пробелы; пусто — стёрто; мусор, ноль, больше 10 000 — ошибка", () => {
    expect(readNum(" 3,5 ")).toBe(3.5);
    expect(readNum("12.25")).toBe(12.25);
    expect(readNum("")).toBeNull();
    for (const bad of ["abc", "0", "-2", "10001", "3,5,1", "1e3"]) expect(readNum(bad)).toBe("bad");
  });
});

describe("таблица комнат: журнал правок для «Далее»", () => {
  it("ничего не меняли — правок нет (можно жать «Далее» сразу)", () => {
    expect(buildPravki(DOC, initialValues(DOC, "ru"), {}, () => T)).toEqual({ ok: true, pravki: [] });
  });
  it("только изменённые клетки: было — число таблицы, стало — ввод, стёртое — null, общая — своей строкой", () => {
    const v = { ...initialValues(DOC, "ru"), "0:shirina": "3,1", "0:dlina": "3,20", "0:ploshchad": "", "obshchaya:ploshchad": "42,5" };
    expect(buildPravki(DOC, v, { "0:shirina": "2026-11-29T10:01:00.000Z" }, () => T)).toEqual({ ok: true, pravki: [
      { stroka: 0, pole: "shirina", bylo: null, stalo: 3.1, vremya: "2026-11-29T10:01:00.000Z" },
      { stroka: 0, pole: "ploshchad", bylo: 9.8, stalo: null, vremya: T },
      { stroka: "obshchaya", pole: "ploshchad", bylo: 41, stalo: 42.5, vremya: T },
    ] });
  });
  it("кривое число — адрес клетки, «Далее» не уходит", () => {
    expect(buildPravki(DOC, { ...initialValues(DOC, "ru"), "0:dlina": "три" }, {}, () => T)).toEqual({ ok: false, bad: "0:dlina" });
  });
});

describe("запись шагов: ключей и заголовков нет", () => {
  it("вырезает Bearer, ключи, картинки base64 и поля-секреты", () => {
    const sk = `sk-ant-${"a".repeat(30)}`;
    const t = scrubText(`Authorization: Bearer ${"b".repeat(20)} ${sk} AIza${"c".repeat(35)} data:image/png;base64,${"D".repeat(60)} "api_key": "x1"`)!;
    for (const s of [sk, "b".repeat(20), "c".repeat(35), "D".repeat(60), "x1"]) expect(t).not.toContain(s);
    expect(scrubText(null)).toBeNull();
    expect(scrubParams({ headers: { a: 1 }, x_api_key: "k", temperature: 0.2, max_tokens: 900, sub: { token: "t", accessToken: "a", n: 1, s: `Bearer ${"e".repeat(12)}` } }))
      .toEqual({ temperature: 0.2, max_tokens: 900, sub: { n: 1, s: "Bearer <вырезано>" } });
  });
});
