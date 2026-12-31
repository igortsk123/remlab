import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { FID_EXPECTED, FID_INPUT, buildFidView, percentOfPrev, ruNum, whenText, type FidInput } from "./fixtures/lk/m4/fid";

// Z3099 (план Астры, задача 166, тип А): состояние «Фид» экрана M4 — данные собираются из известных входных, результат предсказуем и совпадает со строками макета.
// Без браузера, базы и сети. Что проверяется: (1) вид из входных данных равен записанному вручную ожидаемому; (2) КАЖДАЯ строка состояния из
// maket-vse/sverka-en-dannye/izvlecheno.json (ключ m4, состояние fid, без меню) есть в виде, и в виде нет слов без цифр, которых нет в макете; (3) повторный вызов даёт то же,
// входные данные не меняются; (4) процент, числа, даты, «нет данных», столбики графика и подписи оси считаются по входным, а не зашиты; (5) в файле данных нет секретов и часов.

/** Строки состояния fid экрана M4 из izvlecheno.json (`m4.states.fid`, без `menu: true`), по порядку на странице. */
const MAKET_STRINGS = [
  "‹ hoff.ru", "Основной фид", "Карантин", "Принято 12 480 из 16 774 — 74 % от прошлого.", "Каталог не тронут, принять вручную нельзя.",
  "Адрес", "магазин.пример/фид", "Следующий запуск", "31 дек, 06:00", "Файл фида", "12 480 предложений · 28 дек, 05:58", "Последний запуск", "28 дек, 06:00",
  "Последний успешный", "27 дек, 06:00 · 16 774", "Наличие в фиде", "нет данных", "Товары фида ›", "Принято по дням", "1 дек", "пунктир — порог карантина", "30 дек",
  "Макет · данные условные",
] as const;
/** Слова вида без цифр, которых нет в izvlecheno.json: числа из maket.html и общий слот «Успех» из состояния fidy (фид без карантина). */
const OUTSIDE_FID_STATE = ["Успех"];

/** Все строки вида (кроме цвета метки), по порядку. «Принято 12 480 из …» в макете — жирная часть + обычная: здесь они в `note.lead` и `note.rest`. */
const leaves = (v: unknown, out: string[] = []): string[] => {
  if (typeof v === "string") out.push(v);
  else if (Array.isArray(v)) for (const x of v) leaves(x, out);
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) if (k !== "tone" && k !== "kind") leaves(x, out);
  return out;
};
const clone = <T,>(x: T): T => structuredClone(x);
const deepFreeze = <T,>(x: T): T => {
  if (x && typeof x === "object") for (const v of Object.values(x)) deepFreeze(v);
  return Object.freeze(x);
};
const withInput = (patch: (i: FidInput) => void): FidInput => {
  const i = clone(FID_INPUT);
  patch(i);
  return i;
};
const SOURCE = readFileSync(path.join(process.cwd(), "tests/unit/fixtures/lk/m4/fid.ts"), "utf8");

describe("состояние fid экрана M4: вид из входных данных", () => {
  it("вид из известных входных данных равен ожидаемому, записанному вручную по макету", () => {
    expect(buildFidView(FID_INPUT)).toEqual(FID_EXPECTED);
  });

  it("каждая строка состояния из макета есть в виде", () => {
    const have = new Set(leaves(buildFidView(FID_INPUT)));
    const missing = [...new Set(MAKET_STRINGS)].filter((s) => !have.has(s));
    // «Принято 12 480 из … от прошлого.» и «Каталог не тронут…» в макете — один блок: жирное + обычное; обе фразы в виде отдельно
    expect(missing).toEqual([]);
  });

  it("в виде нет слов, которых нет в макете: всё без цифр — из списка макета", () => {
    const known = new Set<string>([...MAKET_STRINGS, ...OUTSIDE_FID_STATE]);
    const invented = leaves(buildFidView(FID_INPUT)).filter((s) => !/\d/.test(s) && !known.has(s));
    expect(invented).toEqual([]);
  });

  it("повторный вызов даёт то же, входные данные не меняются (вход заморожен)", () => {
    const frozen = deepFreeze(clone(FID_INPUT));
    const a = buildFidView(frozen);
    const b = buildFidView(frozen);
    expect(a).toEqual(b);
    expect(a).not.toBe(b);
    expect(frozen).toEqual(FID_INPUT);
  });

  it("процент «от прошлого» считается по входным и округляется до целого, а не отбрасывается: 12480/16774 → 74, 12569/16774 → 75, равное → 100", () => {
    expect(percentOfPrev(12480, 16774)).toBe(74);
    expect(percentOfPrev(12569, 16774)).toBe(75);
    expect(buildFidView(withInput((i) => { i.accepted = 12569; })).note?.lead).toBe("Принято 12 569 из 16 774 — 75 % от прошлого.");
    expect(buildFidView(withInput((i) => { i.accepted = 16774; })).note?.lead).toBe("Принято 16 774 из 16 774 — 100 % от прошлого.");
    expect(buildFidView(withInput((i) => { i.lastSuccess.accepted = 24960; })).note?.lead).toBe("Принято 12 480 из 24 960 — 50 % от прошлого.");
  });

  it("числа с пробелом тысяч, даты «день мес, чч:мм» с нулём в минутах и часах — из входных", () => {
    expect([ruNum(0), ruNum(999), ruNum(1000), ruNum(1234567)]).toEqual(["0", "999", "1 000", "1 234 567"]);
    expect(whenText({ day: 5, month: 1, hour: 9, minute: 7 })).toBe("5 янв, 09:07");
    expect(whenText({ day: 31, month: 12, hour: 23, minute: 59 })).toBe("31 дек, 23:59");
    const v = buildFidView(withInput((i) => { i.file = { offers: 1234, at: { day: 3, month: 11, hour: 0, minute: 5 } }; i.products = 100500; }));
    expect(v.lines[2]).toEqual({ label: "Файл фида", value: "1 234 предложений · 3 ноя, 00:05" });
    expect(v.lines[6]).toEqual({ label: "Товары фида ›", value: "100 500", link: true });
  });

  it("наличие: нет данных → «нет данных», число → оно же с пробелом; последний успешный несёт число прошлого запуска", () => {
    expect(buildFidView(FID_INPUT).lines[5]?.value).toBe("нет данных");
    expect(buildFidView(withInput((i) => { i.inStock = 6583; })).lines[5]?.value).toBe("6 583");
    expect(buildFidView(withInput((i) => { i.inStock = 0; })).lines[5]?.value).toBe("0");
    expect(buildFidView(withInput((i) => { i.lastSuccess = { at: { day: 1, month: 12, hour: 6, minute: 0 }, accepted: 5000 }; i.accepted = 1000; })).lines[4]?.value).toBe("1 дек, 06:00 · 5 000");
  });

  it("график: 30 столбиков, у карантинного и пустого свои метки, высота не меньше 3, порог и подписи оси — из входных", () => {
    const v = buildFidView(FID_INPUT);
    expect(v.chart.bars).toHaveLength(30);
    expect(v.chart.bars.filter((b) => b.kind === "quarantine").map((b) => v.chart.bars.indexOf(b))).toEqual([28]);
    expect(v.chart.bars.filter((b) => b.kind === "empty").map((b) => v.chart.bars.indexOf(b))).toEqual([29]);
    expect(v.chart.bars[29]).toEqual({ height: 3, kind: "empty" });
    expect(v.chart.bars[0]).toEqual({ height: 92, kind: "normal" });
    expect(Math.min(...v.chart.bars.map((b) => b.height))).toBe(3);
    const w = buildFidView(withInput((i) => { i.daily = { month: 11, percents: [100, 2, 0, 80], quarantineIndex: null }; i.threshold = 65; }));
    expect(w.chart.bars).toEqual([{ height: 100, kind: "normal" }, { height: 3, kind: "normal" }, { height: 3, kind: "empty" }, { height: 80, kind: "normal" }]);
    expect(w.chart.threshold).toBe(65);
    expect(w.chart.axis).toEqual(["1 ноя", "пунктир — порог карантина", "4 ноя"]);
  });

  it("фид без карантина: метка «Успех» зелёная, плашки нет; с карантином — «Карантин» жёлтая и плашка", () => {
    const ok = buildFidView(withInput((i) => { i.quarantine = false; }));
    expect(ok.status).toEqual({ label: "Успех", tone: "ok" });
    expect(ok.note).toBeNull();
    expect(buildFidView(FID_INPUT).status).toEqual({ label: "Карантин", tone: "wa" });
    expect(buildFidView(FID_INPUT).note).not.toBeNull();
  });

  it("магазин и название фида берутся из входных: подпись «‹ магазин» и заголовок", () => {
    const v = buildFidView(withInput((i) => { i.shopHost = "divan.ru"; i.feedName = "Дополнительный фид"; }));
    expect([v.back, v.title]).toEqual(["‹ divan.ru", "Дополнительный фид"]);
  });

  it("в файле данных нет секретов, часов, случайности, сети и почт: данные условные", () => {
    expect(SOURCE).not.toMatch(/Date\.now|new Date\(|Math\.random|process\.env|fetch\(|https?:\/\/|[\w.-]+@[\w-]+\.\w+|api[_-]?key|token|secret|password/i);
  });
});
