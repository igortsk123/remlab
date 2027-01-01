import { describe, expect, it } from "vitest";
import { BATCH_SIZE, PAGE_SIZE, batchCount } from "@/lib/mesh-audit/rules";
import { SPISOK_VHOD, gruppa, nesoglasovannosti, procent, rashozhdeniyaMaketa, sobratSpisok, tekstEkrana, type SpisokVhod } from "./fixtures/lk/q70/spisok";

// Z3109 (план Астры №358, тип А, q70 «Проверка мешей», состояние spisok): состояние собирается из известного входа, результат предсказуем.
// Ожидаемые строки ниже — основной текст экрана из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70, состояние spisok, без пунктов меню),
// переписанный вручную: сверка «вид ↔ макет» идёт строка в строку. Сам файл извлечения в репозитории не лежит, тест его не читает.

const kopiya = (v: SpisokVhod): SpisokVhod => structuredClone(v) as SpisokVhod;
function zamorozit<T>(o: T): T {
  if (o && typeof o === "object" && !Object.isFrozen(o)) {
    Object.freeze(o);
    for (const x of Object.values(o as object)) zamorozit(x);
  }
  return o;
}

/** Основной текст экрана в макете, по порядку: как в izvlecheno.json (q70 / spisok), без меню. */
const IZ_MAKETA: string[] = [
  "Проверка мешей",
  "Ставьте «Ок» или «Брак».",
  "Проверено",
  "из 1 236",
  "3D на сервере",
  "Партия 3 из 62",
  "Следующая партия",
  "Все товары", "Диваны", "Кресла", "Столы", "Стулья", "Кровати", "Шкафы",
  "Все", "Не проверены", "Брак", "На переделке", "Нужна замена", "Магазин: все", "Крупно", "Сеткой",
  "#4 · Стул Виндзор, дуб", "ждёт проверки", "✓ Ок", "✕ Брак", "Hoff · 8 990 ₽ · в наличии", "52×50×80 см · путь в 3D 5 из 5", "Подробнее ›",
  "#5 · Диван-кровать Мелоди серый", "брак · переделка 2 из 3", "✓ Ок", "✕ Брак", "Divan.ru · 38 490 ₽ · нет в наличии", "204×92×88 см · путь в 3D 5 из 5", "Подробнее ›",
  "#6 · Диван угловой Нордик левый", "проверен · Анна, 30 дек", "✓ Ок", "✕ Брак", "Hoff · 71 300 ₽ · в наличии", "габариты — · путь в 3D 4 из 5", "Подробнее ›",
  "Назад", "1–20 из 1 236", "Вперёд",
  "Макет · данные условные",
  "«Ок» и «Брак» ставите вы. «Брак» сам уходит на переделку. Просмотрено, но не решено: 980. Проверено 33 %.",
  "Подсказка",
  "В партии 20 товаров: сейчас с 41 по 60 из 1 236. «3D на сервере» — модели партии уже загружены, их можно крутить.",
  "Подсказка",
  "Название или артикул",
  "Название или артикул",
];

describe("q70 spisok: вид собирается из входа", () => {
  const vid = sobratSpisok(SPISOK_VHOD);

  it("сводка: проверено, из скольких, процент и подсказка с теми же числами", () => {
    expect(vid.svodka.proveheno).toBe("Проверено 412");
    expect(vid.svodka.iz).toBe("из 1 236");
    expect(vid.svodka.procent).toBe(33);
    expect(vid.svodka.podskazka).toContain("Просмотрено, но не решено: 980. Проверено 33 %.");
  });
  it("партия: плашка «3D на сервере», «Партия 3 из 62», «Следующая партия», подсказка с диапазоном", () => {
    expect(vid.partiya.plashka).toEqual({ t: "3D на сервере", c: "ok" });
    expect(vid.partiya.nazvanie).toBe("Партия 3 из 62");
    expect(vid.partiya.dalshe).toBe("Следующая партия");
    expect(vid.partiya.podskazka).toContain("В партии 20 товаров: сейчас с 41 по 60 из 1 236.");
  });
  it("чипы разделов: «Все товары» включён и первый; у остальных — «проверено/всего» из входа", () => {
    expect(vid.chips.map((c) => [c.name, c.count, c.on])).toEqual([
      ["Все товары", "412/1 236", true], ["Диваны", "38/120", false], ["Кресла", "12/64", false], ["Столы", "140/210", false],
      ["Стулья", "96/180", false], ["Кровати", "51/118", false], ["Шкафы", "75/544", false],
    ]);
  });
  it("фильтры: «Все» активно, «Магазин: все», «Крупно» активно, поле поиска подписано", () => {
    expect(vid.filtry).toEqual({
      gruppa: ["Все", "Не проверены", "Брак", "На переделке", "Нужна замена"],
      aktivnaya: "Все",
      magazin: "Магазин: все",
      search: "Название или артикул",
      vid: ["Крупно", "Сеткой"],
      aktivnyjVid: "Крупно",
    });
  });
  it("три карточки: у каждой свой итог и цвет плашки, две кнопки, две строки данных", () => {
    expect(vid.kartochki.map((k) => [k.title, k.itog.t, k.itog.c])).toEqual([
      ["#4 · Стул Виндзор, дуб", "ждёт проверки", "gr"],
      ["#5 · Диван-кровать Мелоди серый", "брак · переделка 2 из 3", "wa"],
      ["#6 · Диван угловой Нордик левый", "проверен · Анна, 30 дек", "ok"],
    ]);
    for (const k of vid.kartochki) {
      expect(k.deystviya).toEqual(["✓ Ок", "✕ Брак"]);
      expect(k.podrobnee).toBe("Подробнее ›");
    }
    expect(vid.kartochki[0]!.stroka1).toBe("Hoff · 8 990 ₽ · в наличии");
    expect(vid.kartochki[1]!.stroka1).toBe("Divan.ru · 38 490 ₽ · нет в наличии");
    expect(vid.kartochki[1]!.stroka2).toBe("204×92×88 см · путь в 3D 5 из 5");
    expect(vid.kartochki[2]!.stroka2).toBe("габариты — · путь в 3D 4 из 5");
  });
  it("листалка: «1–20 из 1 236», «Назад» на первой странице отключена", () => {
    expect(vid.pager).toEqual({ text: "1–20 из 1 236", back: "Назад", backOtklyuchena: true, forward: "Вперёд" });
    expect(vid.demo).toBe("Макет · данные условные");
  });
  it("основной текст экрана совпадает с макетом строка в строку", () => {
    expect(tekstEkrana(vid)).toEqual(IZ_MAKETA);
  });
});

describe("q70 spisok: результат предсказуем", () => {
  it("тот же вход — тот же вид; вход не меняется (заморожен) и не зависит от порядка вызовов", () => {
    const a = sobratSpisok(zamorozit(kopiya(SPISOK_VHOD)));
    const b = sobratSpisok(kopiya(SPISOK_VHOD));
    expect(a).toEqual(b);
    expect(sobratSpisok(SPISOK_VHOD)).toEqual(a);
  });
  it("другие числа — другой вид: проверено 500 из 1 000, вторая страница", () => {
    const v = kopiya(SPISOK_VHOD);
    v.total = 1000;
    v.checked = 500;
    v.prosmotrenoNeResheno = 300;
    v.partiya = { nomer: 2, iz: 50, razmer: 20, ot: 21, do: 40, na3DServere: true };
    v.razdely = [{ name: "Диваны", checked: 10, total: 100 }];
    v.stranica = { from: 21, razmer: 20 };
    v.kartochki = v.kartochki.map((k, i) => ({ ...k, rank: 21 + i }));
    const vid = sobratSpisok(v);
    expect(vid.svodka.proveheno).toBe("Проверено 500");
    expect(vid.svodka.iz).toBe("из 1 000");
    expect(vid.svodka.procent).toBe(50);
    expect(vid.partiya.nazvanie).toBe("Партия 2 из 50");
    expect(vid.pager.text).toBe("21–40 из 1 000");
    expect(vid.pager.backOtklyuchena).toBe(false);
    expect(vid.kartochki[0]!.title.startsWith("#21 · ")).toBe(true);
    expect(rashozhdeniyaMaketa(v)).toEqual([]);
  });
  it("последняя страница обрезается по итогу: 1 236 карточек, с 1221 — «1221–1236 из 1 236»", () => {
    const v = kopiya(SPISOK_VHOD);
    v.stranica = { from: 1221, razmer: 20 };
    v.partiya = { nomer: 62, iz: 62, razmer: 20, ot: 1221, do: 1236, na3DServere: true };
    v.kartochki = v.kartochki.map((k, i) => ({ ...k, rank: 1221 + i }));
    expect(sobratSpisok(v).pager.text).toBe("1221–1236 из 1 236");
  });
  it("партия без 3D на сервере: плашки нет, и её слов нет в тексте экрана", () => {
    const v = kopiya(SPISOK_VHOD);
    v.partiya.na3DServere = false;
    const vid = sobratSpisok(v);
    expect(vid.partiya.plashka).toBeNull();
    expect(tekstEkrana(vid).filter((t) => t === "3D на сервере")).toHaveLength(0);
  });
  it("процент — целый, половина вверх; gruppa() ставит пробел тысяч", () => {
    expect(procent(412, 1236)).toBe(33);
    expect(procent(1, 200)).toBe(1);
    expect(procent(0, 5)).toBe(0);
    expect(procent(5, 5)).toBe(100);
    expect(procent(1, 3)).toBe(33);
    expect(procent(2, 3)).toBe(67);
    expect(gruppa(1236)).toBe("1 236");
    expect(gruppa(999)).toBe("999");
    expect(gruppa(1000000)).toBe("1 000 000");
  });
  it("данные макета согласованы: разделы дают ровно общий итог, проценты и партия сходятся", () => {
    expect(nesoglasovannosti(SPISOK_VHOD)).toEqual([]);
    expect(SPISOK_VHOD.razdely.reduce((a, r) => a + r.total, 0)).toBe(SPISOK_VHOD.total);
    expect(SPISOK_VHOD.razdely.reduce((a, r) => a + r.checked, 0)).toBe(SPISOK_VHOD.checked);
    expect(SPISOK_VHOD.partiya.iz).toBe(Math.ceil(SPISOK_VHOD.total / SPISOK_VHOD.partiya.razmer));
  });
});

describe("q70 spisok: несогласованный вход не превращается в неверный экран", () => {
  const PORCHI: Array<[string, (v: SpisokVhod) => void, string]> = [
    ["проверено больше, чем всего", (v) => { v.checked = 1300; }, "проверено 1300 больше, чем всего карточек 1236"],
    ["раздел: проверено больше, чем в нём карточек", (v) => { v.razdely[0]!.checked = 121; }, "в «Диваны» проверено 121 из 120"],
    ["разделы дают больше карточек, чем всего", (v) => { v.razdely[5]!.total = 545; }, "разделы дают 1237 карточек, а всего 1236"],
    ["в разделах проверено больше, чем всего проверено", (v) => { v.razdely[0]!.checked = 39; }, "в разделах проверено 413, а всего проверено 412"],
    ["названия разделов повторяются", (v) => { v.razdely[1]!.name = "Диваны"; }, "названия разделов повторяются"],
    ["число не целое", (v) => { v.checked = 412.5; }, "проверено: 412.5 — должно быть целое не меньше нуля"],
    ["число отрицательное", (v) => { v.total = -1; }, "всего карточек: -1"],
    ["партий не столько, сколько получается из размера", (v) => { v.partiya.iz = 7; }, "партий всего 7, а при размере 20 и 1236 карточках их 62"],
    ["номер партии больше, чем партий", (v) => { v.partiya.nomer = 63; }, "номер партии 63 больше, чем партий всего 62"],
    ["начало партии не то", (v) => { v.partiya.ot = 40; }, "партия 3 начинается с 40, а должна с 41"],
    ["конец партии не тот", (v) => { v.partiya.do = 61; }, "партия 3 кончается на 61, а должна на 60"],
    ["страница дальше, чем карточек", (v) => { v.stranica.from = 1237; }, "страница начинается с 1237, а карточек 1236"],
    ["на странице больше карточек, чем размер страницы", (v) => { v.stranica.razmer = 2; }, "на странице 3 карточек при размере страницы 2"],
    ["номера карточек повторяются", (v) => { v.kartochki[1]!.rank = 4; }, "номера карточек на странице повторяются"],
    ["путь в 3D: пройдено больше, чем шагов", (v) => { v.kartochki[0]!.put3d = { done: 6, of: 5 }; }, "у карточки #4 путь в 3D 6 из 5 — не сходится"],
    ["брак: номер переделки больше «из»", (v) => { v.kartochki[1]!.itog = { vid: "brak", popytka: 4, iz: 3 }; }, "у карточки #5 переделка 4 из 3 — не сходится"],
    ["проверен без «кто»", (v) => { v.kartochki[2]!.itog = { vid: "proveren", kto: " ", kogda: "30 дек" }; }, "у проверенной карточки #6 не названы кто и когда"],
    ["габариты не целые", (v) => { v.kartochki[0]!.gabarity = { w: 52, d: 0, h: 80 }; }, "у карточки #4 габариты должны быть целыми больше нуля"],
    ["цена отрицательная", (v) => { v.kartochki[0]!.priceRub = -5; }, "у карточки #4 цена -5"],
    ["не назван магазин", (v) => { v.kartochki[0]!.shop = " "; }, "у карточки #4 не названы товар или магазин"],
    ["размер партии ноль", (v) => { v.partiya.razmer = 0; }, "размер, номер и начало должны быть не меньше 1"],
  ];
  it.each(PORCHI)("%s — вход называет причину, сборка отказывает", (_imya, isportit, prichina) => {
    const v = kopiya(SPISOK_VHOD);
    isportit(v);
    expect(nesoglasovannosti(v).join(" | ")).toContain(prichina);
    expect(() => sobratSpisok(v)).toThrow("вход «spisok» не согласован");
  });
  it("пустой список — это состояние «pusto», здесь не собирается", () => {
    const v = kopiya(SPISOK_VHOD);
    v.kartochki = [];
    expect(nesoglasovannosti(v).join(" | ")).toContain("это состояние «pusto»");
    expect(() => sobratSpisok(v)).toThrow();
  });
});

describe("q70 spisok: известные расхождения макета называются с числами", () => {
  it("страница «1–20» и партия «с 41 по 60» · карточки #4–#6 вне партии · «не решено» 980 больше непроверенных 824", () => {
    expect(rashozhdeniyaMaketa(SPISOK_VHOD)).toEqual([
      "страница списка «1–20», а плашка партии — «с 41 по 60»",
      "карточки #4, #5, #6 не лежат в диапазоне партии 41–60",
      "«просмотрено, но не решено» 980, а непроверенных всего 824",
    ]);
  });
  it("расхождения не останавливают сборку: вид повторяет макет как есть", () => {
    expect(rashozhdeniyaMaketa(SPISOK_VHOD)).toHaveLength(3);
    expect(() => sobratSpisok(SPISOK_VHOD)).not.toThrow();
  });
  it("известное расхождение с кодом: в макете партия — 20 карточек (62 партии), в коде — 200 (7 партий); тест фиксирует это, пока экран не выровнен", () => {
    expect(PAGE_SIZE).toBe(SPISOK_VHOD.partiya.razmer);
    expect(BATCH_SIZE).toBe(200);
    expect(batchCount(SPISOK_VHOD.total)).toBe(7);
    expect(SPISOK_VHOD.partiya.iz).toBe(62);
  });
});
