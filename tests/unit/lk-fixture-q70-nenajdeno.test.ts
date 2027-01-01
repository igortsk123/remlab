import { describe, expect, it } from "vitest";
import {
  Q70VkhodError,
  VKHOD_NENAJDENO,
  chislo,
  sostoyanieNenajdeno,
  vseStroki,
  type Q70VkhodNenajdeno,
} from "./fixtures/lk/q70/nenajdeno";

// Z3115 (план Астры, №367): данные состояния «Ничего не нашлось» экрана «Проверка мешей» (макет q70, md5 87b0ca7e…).
// Эталон надписей — отдельная копия строк из maket-vse/sverka-en-dannye/izvlecheno.json (q70 → nenajdeno, без левого меню), порядок тот же.
const ETALON_STROKI = [
  "Проверка мешей",
  "Ставьте «Ок» или «Брак».",
  "Проверено",
  "из 1 236",
  "3D на сервере",
  "Партия 3 из 62",
  "Следующая партия",
  "Все товары",
  "Диваны",
  "Кресла",
  "Столы",
  "Стулья",
  "Кровати",
  "Шкафы",
  "Все",
  "Не проверены",
  "Брак",
  "На переделке",
  "Нужна замена",
  "Магазин: Divan.ru",
  "Крупно",
  "Сеткой",
  "Магазин: Divan.ru",
  "Брак",
  "Ничего не нашлось",
  "У Divan.ru нет моделей с браком.",
  "Сбросить фильтры",
  "Макет · данные условные",
  "«Ок» и «Брак» ставите вы. «Брак» сам уходит на переделку. Просмотрено, но не решено: 980. Проверено 33 %.",
  "Подсказка",
  "В партии 20 товаров: сейчас с 41 по 60 из 1 236. «3D на сервере» — модели партии уже загружены, их можно крутить.",
  "Подсказка",
  "Название или артикул",
  "Название или артикул",
  "Убрать фильтр: магазин Divan.ru",
  "Убрать фильтр: брак",
];

function vkhod(izm: Partial<Q70VkhodNenajdeno>): Q70VkhodNenajdeno {
  return { ...VKHOD_NENAJDENO, ...izm };
}

describe("q70 · nenajdeno — данные состояния", () => {
  it("по входным данным макета получаются все надписи макета, в том же порядке (36 строк)", () => {
    expect(vseStroki(sostoyanieNenajdeno())).toEqual(ETALON_STROKI);
    expect(ETALON_STROKI).toHaveLength(36);
  });

  it("счётчики: 412 из 1 236 = 33 %, партия 3 из 62, строки 41–60", () => {
    const s = sostoyanieNenajdeno();
    expect(s.schetchik.iz).toBe("из 1 236");
    expect(s.schetchik.procent).toBe(33);
    expect(s.partiya).toMatchObject({ podpis: "Партия 3 из 62", ot: 41, do: 60, vsegoPartij: 62 });
    expect(s.chipy[0]).toEqual({ podpis: "Все товары", schetchik: "412/1 236", aktiven: true });
    expect(s.chipy.map((c) => c.schetchik)).toEqual(["412/1 236", "38/120", "12/64", "140/210", "96/180", "51/118", "75/544"]);
    expect(s.chipy.filter((c) => c.aktiven)).toHaveLength(1);
  });

  it("пустой ответ: значок, заголовок, фраза с магазином, кнопка сброса; активны фильтры «Брак» и магазин", () => {
    const s = sostoyanieNenajdeno();
    expect(s.pustoj).toEqual({ znachok: "⌕", zagolovok: "Ничего не нашлось", tekst: "У Divan.ru нет моделей с браком.", knopka: "Сбросить фильтры" });
    expect(s.filtry.status.filter((x) => x.aktiven).map((x) => x.podpis)).toEqual(["Брак"]);
    expect(s.aktivnyeFiltry.map((x) => x.ariaLabel)).toEqual(["Убрать фильтр: магазин Divan.ru", "Убрать фильтр: брак"]);
  });

  it("предсказуемо: тот же вход → тот же результат, вход не меняется (заморожен)", () => {
    const a = sostoyanieNenajdeno();
    const b = sostoyanieNenajdeno(VKHOD_NENAJDENO);
    expect(b).toEqual(a);
    expect(Object.isFrozen(VKHOD_NENAJDENO)).toBe(true);
    expect(Object.isFrozen(VKHOD_NENAJDENO.kategorii)).toBe(true);
    expect(JSON.parse(JSON.stringify(a))).toEqual(a);
  });

  it("другой вход — другой результат: магазин, партия, проверено (считаются, а не вписаны)", () => {
    const m = sostoyanieNenajdeno(vkhod({ magazin: "Мебель-Юг" }));
    expect(m.pustoj.tekst).toBe("У Мебель-Юг нет моделей с браком.");
    expect(m.filtry.magazin).toBe("Магазин: Мебель-Юг");
    expect(m.aktivnyeFiltry[0]?.ariaLabel).toBe("Убрать фильтр: магазин Мебель-Юг");

    const p4 = sostoyanieNenajdeno(vkhod({ nomerPartii: 4 }));
    expect(p4.partiya).toMatchObject({ podpis: "Партия 4 из 62", ot: 61, do: 80 });
    expect(p4.partiya.podskazka).toContain("сейчас с 61 по 80 из 1 236");

    const posl = sostoyanieNenajdeno(vkhod({ nomerPartii: 62 }));
    expect(posl.partiya).toMatchObject({ ot: 1221, do: 1236 });      // последняя партия неполная: 16 товаров, верхняя граница = всего

    const kat = [
      { nazvanie: "Диваны", proVereno: 50, vsego: 100 },
      { nazvanie: "Столы", proVereno: 25, vsego: 100 },
    ];
    const dr = sostoyanieNenajdeno(vkhod({ kategorii: kat, proVerenoVsego: 75, razmerPartii: 50, nomerPartii: 2, prosmotrenoNeResheno: 7 }));
    expect(dr.schetchik).toMatchObject({ iz: "из 200", procent: 38 });      // 37,5 → 38
    expect(dr.schetchik.podskazka).toBe("«Ок» и «Брак» ставите вы. «Брак» сам уходит на переделку. Просмотрено, но не решено: 7. Проверено 38 %.");
    expect(dr.partiya.podpis).toBe("Партия 2 из 4");
    expect(dr.chipy[0]?.schetchik).toBe("75/200");
  });

  it("без 3D на сервере плашка пустая (не «3D на сервере»)", () => {
    expect(sostoyanieNenajdeno(vkhod({ partiya3dNaServere: false })).partiya.plashka).toBe("");
  });

  it("неправильный вход отвергается, а не рисуется молча", () => {
    expect(() => sostoyanieNenajdeno(vkhod({ proVerenoVsego: 413 }))).toThrow(Q70VkhodError);      // сумма категорий 412
    expect(() => sostoyanieNenajdeno(vkhod({ nomerPartii: 63 }))).toThrow(/партия 63 вне 1…62/);
    expect(() => sostoyanieNenajdeno(vkhod({ nomerPartii: 0 }))).toThrow(Q70VkhodError);
    expect(() => sostoyanieNenajdeno(vkhod({ razmerPartii: 0 }))).toThrow(Q70VkhodError);
    expect(() => sostoyanieNenajdeno(vkhod({ kategorii: [] }))).toThrow(/нет категорий/);
    expect(() => sostoyanieNenajdeno(vkhod({ kategorii: [{ nazvanie: "Диваны", proVereno: 5, vsego: 3 }], proVerenoVsego: 5 }))).toThrow(/больше, чем всего/);
    expect(() => sostoyanieNenajdeno(vkhod({ magazin: "  " }))).toThrow(/магазин пуст/);
    expect(() => sostoyanieNenajdeno({ ...VKHOD_NENAJDENO, najdeno: 3 as unknown as 0 })).toThrow(/найдено должно быть 0/);
  });

  it("число с тысячами — обычный пробел, как в макете", () => {
    expect(chislo(1236)).toBe("1 236");
    expect(chislo(999)).toBe("999");
    expect(chislo(1234567)).toBe("1 234 567");
    expect(chislo(1236)).not.toContain("\u00a0");
  });
});
