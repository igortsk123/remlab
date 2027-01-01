import { describe, expect, it } from "vitest";
import { MENYU_ADMINA, PUSTO_Q70_VHOD, pustoQ70, type PustoQ70Vhod } from "./fixtures/lk/q70/pusto";

// Z3113 (план Астры №364, тип А): данные состояния «pusto» страницы «Проверка мешей» (q70). Что держим: (1) видимый текст вида — ровно строки состояния из `izvlecheno.json` (ключ q70),
// (2) вид выводится из входных данных: тот же вход → тот же вид, вход не меняется, другие входные → другой заранее известный вид, (3) «pusto» не путается с соседними состояниями:
// мешей больше нуля (список) и включённые фильтры («Ничего не нашлось») — ошибка, (4) кнопка ведёт в существующий пункт меню, текущий пункт один, (5) нет настоящих людей, адресов и ключей.

/** Строки 1–30 состояния `pusto` из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70): логотип-буква «R» (0) и служебные «Макет · данные условные», «Меню» (31, 32) — не экран, сюда не входят. */
const IZVLECHENO: string[] = [
  "RemLab Админ",
  "Админ", "Обзор", "Партнёры", "Счета", "Подписки", "Комиссии", "Все загрузки", "Журнал просмотров", "Ссылки покупателей",
  "Каталог", "Магазины", "Группы товаров", "Правила по группам", "Экзамен планов", "Разметка стилей", "Проверка мешей", "Проверка вырезок", "Некорректные планы",
  "Справка", "Инструкция для программиста", "Как завести партнёра",
  "Владелец", "полный доступ ·", "Выйти",
  "Проверка мешей", "Ставьте «Ок» или «Брак».", "Мешей пока нет", "Модели появятся, когда конвейер сделает 3D.", "Открыть «Магазины»",
];

const копия = (): PustoQ70Vhod => structuredClone(PUSTO_Q70_VHOD);
const глубокоЗамороженный = <T,>(x: T): T => {
  if (x && typeof x === "object") { for (const v of Object.values(x)) глубокоЗамороженный(v); Object.freeze(x); }
  return x;
};

describe("Z3113 · состояние pusto страницы «Проверка мешей»: данные и ожидаемый вид", () => {
  it("видимый текст — ровно строки состояния из izvlecheno.json, в том же порядке", () => {
    expect(IZVLECHENO).toHaveLength(30);
    expect(pustoQ70().tekst).toEqual(IZVLECHENO);
  });

  it("пустой блок: знак, заголовок, пояснение, кнопка и куда она ведёт", () => {
    expect(pustoQ70().pusto).toEqual({ znak: "◇", zagolovok: "Мешей пока нет", tekst: "Модели появятся, когда конвейер сделает 3D.", knopka: "Открыть «Магазины»", vedet: "Магазины" });
    expect(pustoQ70().zagolovok).toBe("Проверка мешей");
    expect(pustoQ70().podpis).toBe("Ставьте «Ок» или «Брак».");
  });

  it("меню: три группы, 18 пунктов, текущий — ровно один, «Проверка мешей»; кнопка ведёт в пункт этого же меню", () => {
    const v = pustoQ70();
    expect(v.menyu.gruppy.map((g) => [g.nazvanie, g.punkty.length])).toEqual([["Админ", 8], ["Каталог", 8], ["Справка", 2]]);
    const текущие = v.menyu.gruppy.flatMap((g) => g.punkty).filter((p) => p.tekushchij);
    expect(текущие.map((p) => p.nazvanie)).toEqual(["Проверка мешей"]);
    expect(v.menyu.gruppy.flatMap((g) => g.punkty.map((p) => p.nazvanie))).toContain(v.pusto.vedet);
    expect(v.menyu.akkaunt).toEqual({ imya: "Владелец", dostup: "полный доступ", vyhod: "Выйти" });
  });

  it("чего на странице нет: полосы «Проверено», партии, чипов категорий, фильтров, страниц — и в тексте их нет", () => {
    const v = pustoQ70();
    expect(v.net).toEqual(["Проверено", "Партия", "Следующая партия", "Все товары", "Не проверены", "Сбросить фильтры", "Вперёд"]);
    for (const чего of v.net) expect(v.tekst.some((s) => s.includes(чего))).toBe(false);
    expect(v.tekst).not.toContain("Ничего не нашлось");
  });

  it("предсказуемость: тот же вход даёт тот же вид; вход не меняется; вид не делит ссылок с входом", () => {
    const vhod = глубокоЗамороженный(копия());   // запись во вход упала бы здесь
    expect(pustoQ70(vhod)).toEqual(pustoQ70(vhod));
    expect(pustoQ70(vhod)).toEqual(pustoQ70());
    expect(vhod).toEqual(PUSTO_Q70_VHOD);
    const a = pustoQ70(); a.net.push("лишнее"); a.menyu.gruppy[0]!.punkty[0]!.nazvanie = "Сломано";
    expect(pustoQ70().net).toHaveLength(7);
    expect(pustoQ70().menyu.gruppy[0]!.punkty[0]!.nazvanie).toBe("Обзор");
    expect(MENYU_ADMINA[0]!.punkty[0]).toBe("Обзор");
  });

  it("другие входные — другой, заранее известный вид: стоим на «Проверка вырезок», кнопка ведёт в «Группы товаров», другой аккаунт", () => {
    const vhod = копия();
    vhod.tekushchij = "Проверка вырезок";
    vhod.knopka_vedet = "Группы товаров";
    vhod.akkaunt = { imya: "Проверяющий", dostup: "только проверка" };
    const v = pustoQ70(vhod);
    expect(v.menyu.gruppy.flatMap((g) => g.punkty).filter((p) => p.tekushchij).map((p) => p.nazvanie)).toEqual(["Проверка вырезок"]);
    expect(v.zagolovok).toBe("Проверка вырезок");
    expect(v.pusto.knopka).toBe("Открыть «Группы товаров»");
    expect(v.tekst.slice(-5)).toEqual(["Проверка вырезок", "Ставьте «Ок» или «Брак».", "Мешей пока нет", "Модели появятся, когда конвейер сделает 3D.", "Открыть «Группы товаров»"]);
    expect(v.tekst.slice(-8, -5)).toEqual(["Проверяющий", "только проверка ·", "Выйти"]);
    expect(v.tekst).not.toContain("Открыть «Магазины»");
  });

  it("мешей больше нуля — это список, а не «pusto»: ошибка с числом", () => {
    const vhod = копия(); vhod.meshej = 1236;
    expect(() => pustoQ70(vhod)).toThrow(/1236 мешей — это список/);
    const один = копия(); один.meshej = 1;
    expect(() => pustoQ70(один)).toThrow(/1 мешей/);
  });

  it("мешей нет, но фильтры включены — это «Ничего не нашлось» (nenajdeno), а не «pusto»", () => {
    const vhod = копия(); vhod.filtry_vklyucheny = true;
    expect(() => pustoQ70(vhod)).toThrow(/Ничего не нашлось/);
  });

  it("противоречивые входные отвергаются: отрицательное и дробное число мешей, нет текущего пункта, кнопка ведёт в несуществующее", () => {
    const a = копия(); a.meshej = -1;
    expect(() => pustoQ70(a)).toThrow(/не целое неотрицательное/);
    const b = копия(); b.meshej = 0.5;
    expect(() => pustoQ70(b)).toThrow(/не целое неотрицательное/);
    const c = копия(); c.tekushchij = "Корзина";
    expect(() => pustoQ70(c)).toThrow(/Нет пункта меню «Корзина»/);
    const d = копия(); d.knopka_vedet = "Корзина";
    expect(() => pustoQ70(d)).toThrow(/такого пункта в меню нет/);
  });

  it("в данных нет настоящих людей, адресов и ключей: ни почты, ни телефона, ни ссылки, ни токена", () => {
    const всё = JSON.stringify([PUSTO_Q70_VHOD, pustoQ70()]);
    expect(всё).not.toMatch(/@|https?:|\+?\d[\d\s()-]{9,}\d|token|secret|ключ|пароль|password/i);
  });
});
