import { describe, expect, it } from "vitest";
import { BATCH_SIZE, PAGE_SIZE } from "@/lib/mesh-audit/rules";
import { DRUGAYA_VHOD, RAZMER_PARTII_MAKETA, SHAGI_PUTI, gruppa, nesoglasovannosti, rashozhdeniyaMaketa, sobratDrugaya, tekstEkrana, type DrugayaVhod } from "./fixtures/lk/q70/drugaya";

// Z3121 (план Астры № 376, тип А, q70 «Проверка мешей», состояние drugaya): вид собирается из известного входа, результат предсказуем.
// Ожидаемые строки — основной текст экрана из `maket-vse/sverka-en-dannye/izvlecheno.json` (q70 / drugaya, без меню), переписанный вручную.
// В самом извлечении у «Цена» нет значения (строка с ценой не попала в файл), в макете она «54 990 ₽» — она вписана сюда по макету.

const kopiya = (v: DrugayaVhod): DrugayaVhod => structuredClone(v);
function zamorozit<T>(o: T): T {
  if (o && typeof o === "object" && !Object.isFrozen(o)) {
    Object.freeze(o);
    for (const x of Object.values(o as object)) zamorozit(x);
  }
  return o;
}

const IZ_MAKETA: string[] = [
  "‹ Проверка мешей",
  "#9 · Диван прямой Сканди 180",
  "Divan.ru · артикул 80419911 · попытка 1",
  "3D — в партии 5",
  "Модель партии 5 ещё не на сервере — виден постер.",
  "✓ Ок",
  "✕ Брак",
  "Что не так",
  "Опишите брак",
  "Товар",
  "Цена", "54 990 ₽",
  "Наличие", "есть",
  "Габариты", "180 × 95 × 84 см",
  "Открыть партию 5 ›",
  "Путь в 3D",
  "Выбор", "Фото", "Габариты", "Стили", "Модель · партия 5",
  "История",
  "Модель готова",
  "27 дек 04:10 · конвейер",
  "Макет · данные условные",
];

describe("q70 drugaya: вид собирается из входа", () => {
  const vid = sobratDrugaya(DRUGAYA_VHOD);

  it("шапка: «назад», заголовок с номером, строка «магазин · артикул · попытка»", () => {
    expect(vid.nazad).toBe("‹ Проверка мешей");
    expect(vid.title).toBe("#9 · Диван прямой Сканди 180");
    expect(vid.lead).toBe("Divan.ru · артикул 80419911 · попытка 1");
  });
  it("плашка «3D — в партии 5» предупреждающая, причина названа тем же номером партии", () => {
    expect(vid.plashka3d).toEqual({ t: "3D — в партии 5", c: "wa" });
    expect(vid.pochemu).toBe("Модель партии 5 ещё не на сервере — виден постер.");
  });
  it("решение: две кнопки «✓ Ок» и «✕ Брак», поле «Что не так» с подсказкой «Опишите брак»", () => {
    expect(vid.deystviya).toEqual(["✓ Ок", "✕ Брак"]);
    expect(vid.zametka).toEqual({ podpis: "Что не так", podskazka: "Опишите брак" });
  });
  it("товар: цена с пробелом тысяч, наличие словом, габариты через «×», ссылка на партию", () => {
    expect(vid.tovar).toEqual({
      zagolovok: "Товар",
      stroki: [["Цена", "54 990 ₽"], ["Наличие", "есть"], ["Габариты", "180 × 95 × 84 см"]],
      ssylka: "Открыть партию 5 ›",
    });
  });
  it("путь в 3D: пять шагов по порядку, у последнего номер партии", () => {
    expect(vid.put).toEqual({ zagolovok: "Путь в 3D", shagi: ["Выбор", "Фото", "Габариты", "Стили", "Модель · партия 5"] });
    expect(SHAGI_PUTI).toEqual(["vybor", "foto", "gabarity", "stili", "model"]);
  });
  it("история: событие и подпись «когда · кто»", () => {
    expect(vid.istoriya).toEqual({ zagolovok: "История", zapisi: [{ t: "Модель готова", small: "27 дек 04:10 · конвейер" }] });
  });
  it("основной текст экрана совпадает с макетом строка в строку", () => {
    expect(tekstEkrana(sobratDrugaya(DRUGAYA_VHOD))).toEqual(IZ_MAKETA);
  });
});

describe("q70 drugaya: результат предсказуем", () => {
  it("тот же вход — тот же вид; вход не меняется (заморожен)", () => {
    const a = sobratDrugaya(zamorozit(kopiya(DRUGAYA_VHOD)));
    expect(sobratDrugaya(kopiya(DRUGAYA_VHOD))).toEqual(a);
    expect(sobratDrugaya(DRUGAYA_VHOD)).toEqual(a);
  });
  it("другой вход — другой вид: партия 2, товар нет в наличии, две записи истории", () => {
    const v = kopiya(DRUGAYA_VHOD);
    v.rank = 25;
    v.nazvanie = "Стул Виндзор";
    v.magazin = "Hoff";
    v.artikul = "123";
    v.popytka = 2;
    v.priceRub = 8990;
    v.vNalichii = false;
    v.gabarity = { w: 52, d: 50, h: 80 };
    v.partiya = { nomer: 2, naServere: false };
    v.istoriya = [
      { sobytie: "Модель готова", kogda: "27 дек 04:10", kto: "конвейер" },
      { sobytie: "Поставлен «Брак»", kogda: "28 дек 10:00", kto: "Анна" },
    ];
    const t = tekstEkrana(sobratDrugaya(v));
    expect(t).toContain("#25 · Стул Виндзор");
    expect(t).toContain("Hoff · артикул 123 · попытка 2");
    expect(t).toContain("3D — в партии 2");
    expect(t).toContain("Модель партии 2 ещё не на сервере — виден постер.");
    expect(t).toContain("8 990 ₽");
    expect(t).toContain("нет");
    expect(t).toContain("52 × 50 × 80 см");
    expect(t).toContain("Модель · партия 2");
    expect(t).toContain("28 дек 10:00 · Анна");
    expect(t.filter((x) => x === "Поставлен «Брак»")).toHaveLength(1);
  });
  it("gruppa() ставит пробел тысяч: 54990 → «54 990», 999 → «999», 1000000 → «1 000 000»", () => {
    expect(gruppa(54990)).toBe("54 990");
    expect(gruppa(999)).toBe("999");
    expect(gruppa(1000000)).toBe("1 000 000");
  });
  it("вход макета согласован", () => {
    expect(nesoglasovannosti(DRUGAYA_VHOD)).toEqual([]);
  });
});

describe("q70 drugaya: несогласованный вход не превращается в экран", () => {
  const PORCHI: Array<[string, (v: DrugayaVhod) => void, string]> = [
    ["номер карточки не целый", (v) => { v.rank = 9.5; }, "номер карточки 9.5"],
    ["номер карточки ноль", (v) => { v.rank = 0; }, "номер карточки 0"],
    ["попытка ноль", (v) => { v.popytka = 0; }, "попытка 0"],
    ["цена отрицательная", (v) => { v.priceRub = -1; }, "цена -1"],
    ["цена не целая", (v) => { v.priceRub = 54990.5; }, "цена 54990.5"],
    ["габарит ноль", (v) => { v.gabarity.d = 0; }, "габариты 180×0×84"],
    ["габарит не целый", (v) => { v.gabarity.h = 84.5; }, "габариты 180×95×84.5"],
    ["артикул с буквами", (v) => { v.artikul = "80419911a"; }, "артикул «80419911a»"],
    ["артикул пустой", (v) => { v.artikul = ""; }, "артикул «»"],
    ["название пустое", (v) => { v.nazvanie = " "; }, "не названы товар или магазин"],
    ["магазин пустой", (v) => { v.magazin = ""; }, "не названы товар или магазин"],
    ["номер партии ноль", (v) => { v.partiya.nomer = 0; }, "номер партии 0"],
    ["модели уже на сервере — это другое состояние", (v) => { v.partiya.naServere = true; }, "это состояние «kartochka»"],
    ["шаг «Модель» не сделан", (v) => { v.put.model = false; }, "шаг «Модель» не сделан"],
    ["модель готова, а в истории записи нет", (v) => { v.istoriya = []; }, "нет записи «Модель готова»"],
    ["в записи истории пусто «кто»", (v) => { v.istoriya[0]!.kto = " "; }, "не названы событие, время или кто"],
    ["в записи истории пусто «когда»", (v) => { v.istoriya[0]!.kogda = ""; }, "не названы событие, время или кто"],
    ["лишний шаг пути", (v) => { (v.put as Record<string, boolean>).lishnij = true; }, "ровно пять шагов"],
    ["шаг пути не булево", (v) => { (v.put as Record<string, unknown>).foto = "да"; }, "ровно пять шагов"],
  ];
  it.each(PORCHI)("%s — вход называет причину, сборка отказывает", (_imya, isportit, prichina) => {
    const v = kopiya(DRUGAYA_VHOD);
    isportit(v);
    expect(nesoglasovannosti(v).join(" | ")).toContain(prichina);
    expect(() => sobratDrugaya(v)).toThrow("вход «drugaya» не согласован");
  });
});

describe("q70 drugaya: известные расхождения макета названы с числами", () => {
  it("карточка #9 при партии в 20 лежит в партии 1, а на экране «партия 5»; в коде партия 200 — тоже партия 1; кнопки — span, поле — div", () => {
    expect(rashozhdeniyaMaketa(DRUGAYA_VHOD)).toEqual([
      "карточка #9 при партии в 20 товаров лежит в партии 1, а на экране «партия 5»",
      "в коде партия — 200 товаров: карточка #9 в партии 1, а не 5",
      "«✓ Ок» и «✕ Брак» в макете — span, а не кнопки; «Опишите брак» — div, а не поле ввода",
    ]);
  });
  it("когда номер партии сходится, расхождений по партии нет (остаётся только про разметку)", () => {
    const v = kopiya(DRUGAYA_VHOD);
    v.partiya.nomer = 1;
    expect(rashozhdeniyaMaketa(v)).toEqual(["«✓ Ок» и «✕ Брак» в макете — span, а не кнопки; «Опишите брак» — div, а не поле ввода"]);
  });
  it("расхождения не мешают собрать вид: он повторяет макет как есть", () => {
    expect(() => sobratDrugaya(DRUGAYA_VHOD)).not.toThrow();
  });
  it("размер партии в макете совпадает со страницей списка (20), а в коде партия — 200: расхождение зафиксировано до выравнивания экрана", () => {
    expect(RAZMER_PARTII_MAKETA).toBe(PAGE_SIZE);
    expect(BATCH_SIZE).toBe(200);
  });
});
