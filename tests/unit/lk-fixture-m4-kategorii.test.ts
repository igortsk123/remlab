import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  gruppa,
  KATEGORII_VHOD,
  nesoglasovannosti,
  sobratKategorii,
  tekstEkrana,
  type KategoriiVhod,
} from "./fixtures/lk/m4/kategorii";

// Z3093 (план Астры №157, тип А, M4, состояние kategorii): данные состояния воспроизводимы — вид собирается из известного входа и совпадает
// с извлечением из макета (`maket-vse/sverka-en-dannye/izvlecheno.json`, ключ m4, состояние kategorii) строка в строку; числа — из макета M4.
// Ожидаемые строки ниже — ПРЯМАЯ копия извлечения (основной текст экрана, 74 строки), а не результат работы проверяемой функции.

const IZVLECHENO: string[] = ["‹ Магазины", "hoff.ru", "Карантин", "фид принят не полностью", "Сайт ↗", "Данные на 30.12 06:00", "Товаров", "Активных", "В наличии", "нет данных", "Модель есть", "принято 12", "Годен", "Не годен", "Не нужна", "Товары", "Фиды", "Категории", "Все товары", "Диваны", "Кресла", "Столы", "Обеденные", "Журнальные", "Письменные", "Стулья", "Кровати", "Шкафы", "Без категории", "⌕ Название или артикул", "Фид: все", "Наличие: все", "Проверка: все", "Все", "Модель есть", "Годен", "Не годен", "Не нужна", "Категория: Столы › Журнальные ×", "Наличие: есть ×", "Сбросить всё", "Путь в 3D: ✓ пройдено · ! замечание · · ещё нет", "Товар", "Наличие", "Путь в 3D", "3D и проверка", "Диван угловой Нордик левый", "NRD-5521 · 71 300 ₽", "Есть", "Модель есть", "Проверен", "Диван-кровать Мелоди серый", "MLD-2204 · 38 490 ₽", "Нет", "Модель есть", "Ожидает переделки", "Стул Виндзор, дуб", "WND-0118 · 8 990 ₽", "Есть", "Модель есть", "Ожидает проверки", "Диван Скандик 3-местный", "SKD-7710 · 52 000 ₽", "Есть", "Годен", "ждёт стилей", "Диван угловой Лофт", "LFT-3300 · 64 900 ₽", "Нет данных", "Не годен", "нет габаритов", "1–20 из 1 090", "Назад", "Вперёд"];

type Mut<T> = { -readonly [K in keyof T]: T[K] extends ReadonlyArray<infer U> ? Mut<U>[] : T[K] extends object ? Mut<T[K]> : T[K] };

const vid = () => sobratKategorii(KATEGORII_VHOD);
/** Копия входа с правкой — чтобы проверять, что испорченный вход не проходит; исходный вход не трогается. */
const isporchennyj = (pravka: (v: Mut<KategoriiVhod>) => void): KategoriiVhod => {
  const v = structuredClone(KATEGORII_VHOD) as Mut<KategoriiVhod>;
  pravka(v);
  return v;
};

describe("M4 kategorii: вид собирается из входа и совпадает с макетом", () => {
  it("основной текст экрана совпадает с извлечением из макета строка в строку (74 строки, тот же порядок)", () => {
    const t = tekstEkrana(vid());
    expect(t).toHaveLength(IZVLECHENO.length);
    expect(t).toEqual(IZVLECHENO);
  });

  it("воспроизводимо: два вызова дают равный вид, но разные объекты; вход функцией не меняется", () => {
    const do_ = JSON.stringify(KATEGORII_VHOD);
    expect(vid()).toEqual(vid());
    expect(vid()).not.toBe(vid());
    expect(JSON.stringify(KATEGORII_VHOD)).toBe(do_);
  });

  it("счётчики шапки магазина — как в макете (hoff.ru)", () => {
    expect(vid().stats).toEqual([
      { label: "Товаров", value: "23 009" },
      { label: "Активных", value: "16 774" },
      { label: "В наличии", value: "—", note: "нет данных" },
      { label: "Модель есть", value: "740", note: "принято 12" },
      { label: "Годен", value: "6 205" },
      { label: "Не годен", value: "9 829" },
      { label: "Не нужна", value: "6 235" },
    ]);
    expect(vid().tabs).toEqual([{ label: "Товары", count: "23 009", on: true }, { label: "Фиды", count: "2", on: false }]);
    expect(vid().shop.pill).toEqual({ t: "Карантин", c: "wa" });
  });

  it("дерево категорий: Столы раскрыты, выделена подкатегория «Журнальные», счётчики из макета", () => {
    const r = vid().tree.rows;
    expect(r.map((x) => [x.name, x.count])).toEqual([
      ["Все товары", "23 009"], ["Диваны", "1 240"], ["Кресла", "980"], ["Столы", "3 120"], ["Обеденные", "1 480"], ["Журнальные", "1 090"],
      ["Письменные", "550"], ["Стулья", "2 760"], ["Кровати", "1 310"], ["Шкафы", "2 940"], ["Без категории", "10 659"],
    ]);
    expect(r.filter((x) => x.current).map((x) => x.name)).toEqual(["Журнальные"]);
    expect(r.find((x) => x.name === "Столы")!.arrow).toBe("⌄");
    expect(r.find((x) => x.name === "Диваны")!.arrow).toBe("›");
    expect(r.find((x) => x.name === "Стулья")!.arrow).toBe("");
    expect(r.filter((x) => x.level === 1).map((x) => x.name)).toEqual(["Обеденные", "Журнальные", "Письменные"]);
    expect(r.some((x) => x.empty)).toBe(false); // пустая «Кресла-качалки» видна только при открытых «Кресла» — это состояние «пусто-товаров», не это
  });

  it("плашки товаров и подписи миниатюр: статус по товару определён входом, без домыслов", () => {
    const t = vid().tablica;
    expect(t.rows.map((x) => [x.nalichie, x.model])).toEqual([
      [{ t: "Есть", c: "ok" }, { t: "Модель есть", c: "ok" }],
      [{ t: "Нет", c: "gr" }, { t: "Модель есть", c: "ok" }],
      [{ t: "Есть", c: "ok" }, { t: "Модель есть", c: "ok" }],
      [{ t: "Есть", c: "ok" }, { t: "Годен", c: "wa" }],
      [{ t: "Нет данных", c: "gr" }, { t: "Не годен", c: "er" }],
    ]);
    // извлечение даёт 6 подписей = 3 на раскладку (ПК и телефон): Скандик без фото и без модели, Лофт без модели
    expect(t.miniatyury).toEqual(["фото не загрузилось", "модели нет", "модели нет"]);
  });

  it("строка «1–20 из N» берёт N из открытой категории; листок категорий — «Показать N товаров»", () => {
    expect(vid().pager.text).toBe("1–20 из 1 090");
    expect(vid().listok.acts).toEqual(["Сбросить", "Показать 1 090 товаров"]);
    expect(vid().listok.title).toBe("Категории");
    expect(vid().listok.rows).toEqual(vid().tree.rows);
    // другая категория — другое число (Письменные 550), значит оно не зашито
    const v = sobratKategorii(isporchennyj((x) => { x.cur = "Письменные"; }));
    expect(v.pager.text).toBe("1–20 из 550");
    expect(v.filtry.chips[0]).toBe("Категория: Столы › Письменные ×");
    expect(v.listok.acts[1]).toBe("Показать 550 товаров");
  });

  it("страница: вторая — «21–40 из 1 090»; в маленькой категории «до» обрезается по числу товаров («1–12 из 12»)", () => {
    expect(sobratKategorii(isporchennyj((x) => { x.stranica = { from: 21, razmer: 20 }; })).pager.text).toBe("21–40 из 1 090");
    const malyj = isporchennyj((x) => {
      x.shop.tovarov = 12; x.shop.aktivnyh = 12; x.shop.modelEst = 12; x.shop.modelPrinyato = 0; x.shop.godnyh = 0; x.shop.negodnyh = 0; x.shop.nenuzhnyh = 0;
      x.tree = [{ name: "Столы", count: 12, children: [{ name: "Журнальные", count: 12 }] }];
    });
    expect(nesoglasovannosti(malyj)).toEqual([]);
    expect(sobratKategorii(malyj).pager.text).toBe("1–12 из 12");
  });
});

describe("M4 kategorii: разделитель тысяч", () => {
  it.each([[0, "0"], [7, "7"], [999, "999"], [1000, "1 000"], [1090, "1 090"], [23009, "23 009"], [10659, "10 659"], [1234567, "1 234 567"], [-1500, "−1 500"]])(
    "gruppa(%i) = %s",
    (n, ozhidaem) => {
      expect(gruppa(n)).toBe(ozhidaem);
    },
  );

  it("разделитель — обычный пробел (как в макете и в извлечении), не неразрывный", () => {
    expect(gruppa(23009).charCodeAt(2)).toBe(0x20);
    expect(IZVLECHENO.some((x) => x.includes("\u00a0"))).toBe(false);
  });
});

describe("M4 kategorii: согласованность входа (тест отличает правильное от неправильного)", () => {
  it("исходный вход согласован: ни одного замечания", () => {
    expect(nesoglasovannosti(KATEGORII_VHOD)).toEqual([]);
  });

  it("счётчики 3D не сходятся с общим числом → замечание с числами, вид не собирается", () => {
    const v = isporchennyj((x) => { x.shop.godnyh += 1; });
    expect(nesoglasovannosti(v)).toEqual([expect.stringContaining("= 23010 ≠ товаров магазина 23009")]);
    expect(() => sobratKategorii(v)).toThrow(/не согласован/);
  });

  it("сумма верхних категорий не сходится с товарами магазина", () => {
    const v = isporchennyj((x) => { x.shop.tovarov += 1; x.shop.nenuzhnyh += 1; });
    expect(nesoglasovannosti(v)).toEqual([expect.stringContaining("сумма категорий верхнего уровня 23009 ≠ товаров магазина 23010")]);
  });

  it("подкатегории дают больше, чем родитель", () => {
    const v = isporchennyj((x) => { x.tree[0]!.children[0]!.count = 10000; });
    expect(nesoglasovannosti(v).some((b) => b.includes("«Диваны» подкатегории дают"))).toBe(true);
  });

  it("открытой категории нет в дереве / нет такой подкатегории", () => {
    expect(nesoglasovannosti(isporchennyj((x) => { x.open = "Лампы"; }))).toContain("открытой категории «Лампы» нет в дереве");
    expect(nesoglasovannosti(isporchennyj((x) => { x.cur = "Угловые"; }))).toContain("в «Столы» нет подкатегории «Угловые»");
  });

  it("принято моделей больше, чем «Модель есть»; активных больше, чем товаров", () => {
    expect(nesoglasovannosti(isporchennyj((x) => { x.shop.modelPrinyato = 741; })).join("|")).toContain("принято моделей 741 больше");
    expect(nesoglasovannosti(isporchennyj((x) => { x.shop.aktivnyh = 23010; })).join("|")).toContain("активных 23010 больше");
  });

  it("страница дальше, чем есть товаров, и нулевой размер — замечания", () => {
    expect(nesoglasovannosti(isporchennyj((x) => { x.stranica = { from: 2000, razmer: 20 }; })).join("|")).toContain("страница начинается с 2000");
    expect(nesoglasovannosti(isporchennyj((x) => { x.stranica = { from: 1, razmer: 0 }; })).join("|")).toContain("размер и начало");
  });

  it("«В наличии»: нет данных → прочерк и пометка; есть число → число без пометки", () => {
    const stat = sobratKategorii(isporchennyj((x) => { x.shop.vNalichii = 6583; })).stats.find((z) => z.label === "В наличии")!;
    expect(stat).toEqual({ label: "В наличии", value: "6 583" });
  });

  it("в файле фикстуры нет секретов, почты, телефонов и ссылок на базу (данные условные)", () => {
    const text = readFileSync("tests/unit/fixtures/lk/m4/kategorii.ts", "utf8");
    expect(text).not.toMatch(/@[a-z0-9-]+\.[a-z]{2,}/i);
    expect(text).not.toMatch(/postgres(ql)?:\/\//i);
    expect(text).not.toMatch(/\+\d[\d\s()-]{9,}\d/);
    expect(text).not.toMatch(/(api[_-]?key|secret|token|password)\s*[:=]/i);
  });
});
