import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { FIDY_EXPECTED, FIDY_INPUT, buildFidyView, ruNum, type FidyInput } from "./fixtures/lk/m4/fidy";

// Z3095 (план Астры, задача 160, тип А): состояние «Фиды» экрана M4 — данные собираются из известных входных, результат предсказуем и совпадает со строками макета.
// Без браузера, базы и сети. Что проверяется: (1) вид из входных данных равен записанному вручную ожидаемому; (2) КАЖДАЯ строка состояния из
// maket-vse/sverka-en-dannye/izvlecheno.json (ключ m4, состояние fidy, не меню) есть в виде, и в виде нет слов, которых нет в макете; (3) повторный вызов даёт то же,
// входные данные не меняются; (4) числа, даты, плитка «—», счётчики вкладок и пустой список считаются по входным, а не зашиты; (5) в файле данных нет секретов и часов.

/** Строки состояния fidy экрана M4 из izvlecheno.json (`m4.states.fidy`, без `menu: true`), по порядку на странице. */
const MAKET_STRINGS = [
  "‹ Магазины", "hoff.ru", "Карантин", "фид принят не полностью", "Сайт ↗", "Данные на 30.12 06:00", "Товаров", "Активных", "В наличии", "нет данных",
  "Модель есть", "принято 12", "Годен", "Не годен", "Не нужна", "Товары", "Фиды", "Неполный фид принимаем, пропавшее не удаляем", "Фид", "Обновлён", "Итог", "Принято",
  "Основной фид", "28 дек, 06:00", "Карантин", "было 16 774", "Дополнительный фид", "30 дек, 06:10", "Успех", "было 6 240", "Макет · данные условные",
  "Берём сразу то, что читается; пропавшие из фида товары из каталога не удаляем", "Подсказка",
] as const;
/** Строки макета, где число входит в текст и считается по входным данным (в izvlecheno.json цифры плиток и столбца «Принято» не выписаны — они из maket.html). */
const NUMERIC_ONLY = ["—"];

const leaves = (v: unknown, out: string[] = []): string[] => {
  if (typeof v === "string") out.push(v);
  else if (Array.isArray(v)) for (const x of v) leaves(x, out);
  else if (v && typeof v === "object") for (const [k, x] of Object.entries(v)) if (k !== "tone") leaves(x, out);
  return out;
};
const clone = <T,>(x: T): T => structuredClone(x);
const deepFreeze = <T,>(x: T): T => {
  if (x && typeof x === "object") for (const v of Object.values(x)) deepFreeze(v);
  return Object.freeze(x);
};
const withInput = (patch: (i: FidyInput) => void): FidyInput => {
  const i = clone(FIDY_INPUT);
  patch(i);
  return i;
};

describe("состояние fidy экрана M4: вид из входных данных", () => {
  it("вид из известных входных данных равен ожидаемому, записанному вручную по макету", () => {
    expect(buildFidyView(FIDY_INPUT)).toEqual(FIDY_EXPECTED);
  });

  it("каждая строка состояния из макета есть в виде", () => {
    const have = new Set(leaves(buildFidyView(FIDY_INPUT)));
    const missing = [...new Set(MAKET_STRINGS)].filter((s) => !have.has(s));
    expect(missing).toEqual([]);
  });

  it("в виде нет слов, которых нет в макете: всё без цифр — из списка макета", () => {
    const known = new Set<string>([...MAKET_STRINGS, ...NUMERIC_ONLY]);
    const invented = leaves(buildFidyView(FIDY_INPUT)).filter((s) => !/\d/.test(s) && !known.has(s));
    expect(invented).toEqual([]);
  });

  it("повторный вызов даёт то же, входные данные не меняются (вход заморожен)", () => {
    const frozen = deepFreeze(clone(FIDY_INPUT));
    const a = buildFidyView(frozen);
    const b = buildFidyView(frozen);
    expect(a).toEqual(b);
    expect(a).not.toBe(b);
    expect(frozen).toEqual(FIDY_INPUT);
  });

  it("таблица и карточки на телефоне — одни и те же фиды в том же порядке с теми же числами", () => {
    const v = buildFidyView(FIDY_INPUT);
    expect(v.cards).toHaveLength(v.table.rows.length);
    v.table.rows.forEach((r, i) => {
      const c = v.cards[i]!;
      expect(c.title).toBe(r.name);
      expect(c.outcome).toEqual(r.outcome);
      expect(c.meta).toBe(`обновлён ${r.updated} · принято ${r.accepted} (${r.was})`);
    });
  });
});

describe("считается по входным данным, а не зашито", () => {
  it("число с пробелом между тысячами", () => {
    expect([0, 7, 999, 1000, 6240, 16774, 23009, 1234567].map(ruNum)).toEqual(["0", "7", "999", "1 000", "6 240", "16 774", "23 009", "1 234 567"]);
  });

  it("есть данные о наличии — плитка с числом и без пояснения «нет данных»", () => {
    const t = buildFidyView(withInput((i) => { i.counts.inStock = 6583; })).tiles[2]!;
    expect(t).toEqual({ label: "В наличии", value: "6 583" });
    expect(buildFidyView(FIDY_INPUT).tiles[2]).toEqual({ label: "В наличии", value: "—", note: "нет данных" });
  });

  it("нулевое наличие — это «0», а не «нет данных»", () => {
    expect(buildFidyView(withInput((i) => { i.counts.inStock = 0; })).tiles[2]).toEqual({ label: "В наличии", value: "0" });
  });

  it("плитки и пояснение «принято N» следуют за счётчиками", () => {
    const v = buildFidyView(withInput((i) => { Object.assign(i.counts, { total: 1166, active: 823, withModel: 0, modelAccepted: 0, good: 1, bad: 2, notNeeded: 3 }); }));
    expect(v.tiles.map((t) => t.value)).toEqual(["1 166", "823", "—", "0", "1", "2", "3"]);
    expect(v.tiles[3]!.note).toBe("принято 0");
    expect(v.tabs[0]).toEqual({ label: "Товары", count: "1 166", active: false });
  });

  it("магазин без карантина: итог «Успех», пояснения под названием нет", () => {
    const v = buildFidyView(withInput((i) => { i.shop = { host: "divan.ru", quarantine: false }; }));
    expect(v.title).toBe("divan.ru");
    expect(v.status).toEqual({ label: "Успех", tone: "ok" });
    expect(v.lead).toBeNull();
    expect(buildFidyView(FIDY_INPUT).status).toEqual({ label: "Карантин", tone: "wa" });
  });

  it("даты: месяц по номеру, часы и минуты с нулём, подпись «Данные на ДД.ММ ЧЧ:ММ»", () => {
    const v = buildFidyView(withInput((i) => {
      i.freshAt = { day: 5, month: 1, hour: 9, minute: 5 };
      i.feeds = [{ name: "Фид", updatedAt: { day: 1, month: 3, hour: 23, minute: 59 }, outcome: "success", accepted: 1, was: 1 }];
    }));
    expect(v.fresh).toBe("Данные на 05.01 09:05");
    expect(v.table.rows[0]!.updated).toBe("1 мар, 23:59");
    const months = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12].map((month) => buildFidyView(withInput((i) => { i.feeds = [{ ...i.feeds[0]!, updatedAt: { day: 10, month, hour: 0, minute: 0 } }]; })).table.rows[0]!.updated);
    expect(months).toEqual(["10 янв, 00:00", "10 фев, 00:00", "10 мар, 00:00", "10 апр, 00:00", "10 май, 00:00", "10 июн, 00:00", "10 июл, 00:00", "10 авг, 00:00", "10 сен, 00:00", "10 окт, 00:00", "10 ноя, 00:00", "10 дек, 00:00"]);
  });

  it("счётчик вкладки «Фиды» — число фидов; порядок фидов сохраняется", () => {
    const three = buildFidyView(withInput((i) => { i.feeds = [...i.feeds, { name: "Третий фид", updatedAt: { day: 29, month: 12, hour: 12, minute: 30 }, outcome: "success", accepted: 10, was: 10 }]; }));
    expect(three.tabs[1]).toEqual({ label: "Фиды", count: "3", active: true });
    expect(three.table.rows.map((r) => r.name)).toEqual(["Основной фид", "Дополнительный фид", "Третий фид"]);
    expect(three.cards.map((c) => c.title)).toEqual(["Основной фид", "Дополнительный фид", "Третий фид"]);
    expect(three.table.rows[2]).toEqual({ name: "Третий фид", updated: "29 дек, 12:30", outcome: { label: "Успех", tone: "ok" }, accepted: "10", was: "было 10" });
  });

  it("фидов нет: пустые таблица и карточки, вкладка «Фиды 0», признак noFeeds; с фидами признак снят", () => {
    const v = buildFidyView(withInput((i) => { i.feeds = []; }));
    expect(v.noFeeds).toBe(true);
    expect(v.table.rows).toEqual([]);
    expect(v.cards).toEqual([]);
    expect(v.tabs[1]!.count).toBe("0");
    expect(v.table.head).toEqual(["Фид", "Обновлён", "Итог", "Принято"]);
    expect(buildFidyView(FIDY_INPUT).noFeeds).toBe(false);
  });

  it("вкладка «Фиды» выбрана, «Товары» — нет", () => {
    expect(buildFidyView(FIDY_INPUT).tabs.map((t) => t.active)).toEqual([false, true]);
  });
});

describe("файл данных", () => {
  const src = readFileSync("tests/unit/fixtures/lk/m4/fidy.ts", "utf8");
  const code = src.replace(/\/\/.*$/gm, "");

  it("без секретов и людей: нет почты, ссылок, длинных ключей и телефонов", () => {
    expect(code).not.toMatch(/@/);
    expect(code).not.toMatch(/https?:/i);
    expect(code).not.toMatch(/[A-Za-z0-9_-]{32,}/);
    expect(code).not.toMatch(/\+?\d[\d\s()-]{9,}\d/);
  });

  it("чистая функция: нет импортов, часов, случайных чисел, сети и файлов", () => {
    expect(code).not.toMatch(/^\s*import\s/m);
    expect(code).not.toMatch(/\b(Date|Math\.random|fetch|process\.env|readFileSync|require)\b/);
  });
});
