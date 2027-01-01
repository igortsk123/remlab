// Z3107 (план Астры №178, тип А, M4, состояние «Ошибка»): данные состояния собираются из известных входных, результат предсказуем.
// Ожидаемый вид — литерал из макета (maket-vse/vozdukh/m4) и из izvlecheno.json (ключ m4, oshibka), не вывод самой функции.
import { describe, expect, it } from "vitest";
import {
  M4_FAILED,
  M4_OSHIBKA_EXPECTED,
  M4_OSHIBKA_INPUT,
  M4_STATUS,
  buildM4Oshibka,
  freshStamp,
  groupDigits,
  type M4OshibkaInput,
  type M4OshibkaView,
} from "@/tests/unit/fixtures/lk/m4/oshibka";

const withTotals = (t: Partial<M4OshibkaInput["totals"]>, rest: Partial<M4OshibkaInput> = {}): M4OshibkaInput => ({
  ...M4_OSHIBKA_INPUT,
  ...rest,
  totals: { ...M4_OSHIBKA_INPUT.totals, ...t },
});

/** Видимые подписи по порядку сверху вниз — без чисел (в izvlecheno.json чисто цифровые строки не попадают). */
function labelsOf(v: M4OshibkaView): string[] {
  const out: string[] = [v.back, v.title, ...v.statuses.map((s) => s.label)];
  if (v.lead) out.push(v.lead);
  out.push(v.site, v.fresh);
  for (const s of v.stats) { out.push(s.label); if (s.note) out.push(s.note); }
  out.push(...v.tabs.map((t) => t.label), v.error.title, v.error.hint, v.error.retry, v.demo);
  return out;
}

// Подписи страницы (без меню) из maket-vse/sverka-en-dannye/izvlecheno.json, m4 → oshibka, menu=false, по порядку.
const IZVLECHENO_M4_OSHIBKA = [
  "‹ Магазины", "hoff.ru", "Карантин", "фид принят не полностью", "Сайт ↗", "Данные на 30.12 06:00",
  "Товаров", "Активных", "В наличии", "нет данных", "Модель есть", "принято 12", "Годен", "Не годен", "Не нужна",
  "Товары", "Фиды", "Товары не загрузились.", "Отметки сохранены. Не помогло — напишите в чат.", "Повторить", "Макет · данные условные",
];

describe("Z3107: M4, состояние oshibka — данные состояния", () => {
  it("из входных данных макета собирается ровно ожидаемый вид (литерал)", () => {
    expect(buildM4Oshibka(M4_OSHIBKA_INPUT)).toEqual(M4_OSHIBKA_EXPECTED);
  });

  it("подписи совпадают с извлечённым из макета по тексту и по порядку", () => {
    expect(labelsOf(buildM4Oshibka(M4_OSHIBKA_INPUT))).toEqual(IZVLECHENO_M4_OSHIBKA);
    expect(labelsOf(M4_OSHIBKA_EXPECTED)).toEqual(IZVLECHENO_M4_OSHIBKA);
  });

  it("счётчики: семь плиток в порядке макета, наличие неизвестно — тире и «нет данных»", () => {
    const v = buildM4Oshibka(M4_OSHIBKA_INPUT);
    expect(v.stats.map((s) => [s.label, s.value])).toEqual([
      ["Товаров", "23 009"], ["Активных", "16 774"], ["В наличии", "—"], ["Модель есть", "740"], ["Годен", "6 205"], ["Не годен", "9 829"], ["Не нужна", "6 235"],
    ]);
    expect(v.stats.filter((s) => s.note).map((s) => [s.label, s.note])).toEqual([["В наличии", "нет данных"], ["Модель есть", "принято 12"]]);
    expect(v.tabs).toEqual([{ label: "Товары", count: "23 009", active: true }, { label: "Фиды", count: "2", active: false }]);
  });

  it("состояние ошибки: блок с role=alert и «Повторить», списка и фильтров нет", () => {
    const v = buildM4Oshibka(M4_OSHIBKA_INPUT);
    expect(v.error).toEqual({ role: "alert", title: M4_FAILED.products.title, hint: M4_FAILED.products.hint, retry: "Повторить" });
    expect(v.table).toBeNull();
    expect(v.filters).toBeNull();
    expect(v.tabs.filter((t) => t.active).map((t) => t.label)).toEqual(["Товары"]);
  });

  it("другие входные дают предсказуемо другой вид: наличие известно, другие статусы, без фразы, другое время", () => {
    const v = buildM4Oshibka(withTotals({ inStock: 6583, products: 9975, active: 6629, withModel: 1805 }, {
      shop: "divan.ru", statuses: ["stale", "empty"], lead: null, updatedAt: "2027-01-01 00:05", accepted: 0, feeds: 11,
    }));
    expect(v.title).toBe("divan.ru");
    expect(v.statuses).toEqual([{ label: "Давно не обновлялся", tone: "danger" }, { label: "Пусто", tone: "neutral" }]);
    expect(v.lead).toBeNull();
    expect(v.fresh).toBe("Данные на 01.01 00:05");
    expect(v.stats[0]).toEqual({ label: "Товаров", value: "9 975", note: null });
    expect(v.stats[2]).toEqual({ label: "В наличии", value: "6 583", note: null });
    expect(v.stats[3]).toEqual({ label: "Модель есть", value: "1 805", note: "принято 0" });
    expect(v.tabs[0]!.count).toBe("9 975");
    expect(v.tabs[1]!.count).toBe("11");
    expect(labelsOf(v)).not.toContain("нет данных");
  });

  it("наличие 0 — это «0», а не «нет данных» (ноль не путается с неизвестным)", () => {
    const s = buildM4Oshibka(withTotals({ inStock: 0 })).stats[2]!;
    expect(s).toEqual({ label: "В наличии", value: "0", note: null });
  });

  it("плашки статусов: все пять из списка макета, тон по классу wa/ok/er/gr", () => {
    expect(Object.fromEntries(Object.entries(M4_STATUS).map(([k, s]) => [k, [s.label, s.tone]]))).toEqual({
      quarantine: ["Карантин", "warning"], success: ["Успех", "success"], stale: ["Давно не обновлялся", "danger"], empty: ["Пусто", "neutral"], never: ["Не запускался", "neutral"],
    });
  });

  it("разряды: границы 0, 999, 1000, 1 234 567", () => {
    expect([0, 7, 999, 1000, 12345, 123456, 1234567].map(groupDigits)).toEqual(["0", "7", "999", "1 000", "12 345", "123 456", "1 234 567"]);
  });

  it("время: только «ГГГГ-ММ-ДД чч:мм», без часового пояса; кривое — ошибка", () => {
    expect(freshStamp("2026-12-30 06:00")).toBe("Данные на 30.12 06:00");
    expect(freshStamp("2026-01-09 23:59")).toBe("Данные на 09.01 23:59");
    for (const bad of ["", "2026-12-30T06:00", "2026-13-01 00:00", "2026-12-32 00:00", "2026-12-30 24:00", "2026-12-30 06:60", "30.12.2026 06:00", "2026-12-30 06:00Z", "2026-12-30 6:00"]) {
      expect(() => freshStamp(bad), bad).toThrow(RangeError);
    }
  });

  it("плохой счётчик — ошибка, а не «NaN» на экране", () => {
    for (const bad of [-1, 1.5, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(() => groupDigits(bad), String(bad)).toThrow(RangeError);
      expect(() => buildM4Oshibka(withTotals({ active: bad })), String(bad)).toThrow(RangeError);
    }
    expect(() => buildM4Oshibka(withTotals({}, { feeds: -2 }))).toThrow(RangeError);
    expect(() => buildM4Oshibka(withTotals({}, { accepted: 0.5 }))).toThrow(RangeError);
    expect(() => buildM4Oshibka(withTotals({}, { shop: "   " }))).toThrow(RangeError);
  });

  it("чистота: вход не меняется, повтор даёт то же самое, вид не делит объекты с таблицей статусов", () => {
    const frozen = JSON.parse(JSON.stringify(M4_OSHIBKA_INPUT)) as M4OshibkaInput;
    const before = JSON.stringify(frozen);
    const a = buildM4Oshibka(frozen);
    const b = buildM4Oshibka(frozen);
    expect(JSON.stringify(frozen)).toBe(before);
    expect(a).toEqual(b);
    a.statuses[0]!.label = "ИЗМЕНЕНО";
    expect(M4_STATUS.quarantine.label).toBe("Карантин");
    expect(buildM4Oshibka(M4_OSHIBKA_INPUT).statuses[0]!.label).toBe("Карантин");
  });

  it("данные условные и сходятся: всего = активных + не нужна; активных = годен + не годен + модель есть; секретов и людей нет", () => {
    const t = M4_OSHIBKA_INPUT.totals;
    expect(t.products).toBe(t.active + t.notNeeded);
    expect(t.active).toBe(t.fit + t.unfit + t.withModel);
    expect(t.withModel).toBeGreaterThanOrEqual(M4_OSHIBKA_INPUT.accepted);
    const text = JSON.stringify([M4_OSHIBKA_INPUT, M4_OSHIBKA_EXPECTED, M4_STATUS, M4_FAILED]);
    expect(text).not.toMatch(/@|https?:|\/\/|token|secret|password|passwd|api[_-]?key|bearer|\+?\d{10,}/i);
  });
});
