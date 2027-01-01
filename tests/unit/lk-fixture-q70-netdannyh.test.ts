import { describe, expect, it } from "vitest";
import { MENYU_ADMINA, NETDANNYH_VHOD, netDannyh, type NetDannyhVhod } from "./fixtures/lk/q70/netdannyh";

// Z3119 (план Астры №373, тип А): данные состояния «netdannyh» карточки меша на странице «Проверка мешей» (q70). Что держим: (1) видимый текст вида — ровно строки состояния из
// `izvlecheno.json` (ключ q70), (2) вид выводится из входных данных: тот же вход → тот же вид, вход не меняется, другие входные → другой заранее известный вид,
// (3) «netdannyh» не путается с обычной карточкой: товар есть в снимке, либо товара нет, но поле заполнено — ошибка, (4) «Ок» и «Брак» доступны, (5) нет настоящих людей, адресов и ключей.

/** Строки 1–25 (меню и аккаунт) и 26–43 (карточка) состояния `netdannyh` из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70): логотип-буква «R» (0) и служебные «Макет · данные условные», «Меню» (44, 45) — не экран. */
const IZVLECHENO: string[] = [
  "RemLab Админ",
  "Админ", "Обзор", "Партнёры", "Счета", "Подписки", "Комиссии", "Все загрузки", "Журнал просмотров", "Ссылки покупателей",
  "Каталог", "Магазины", "Группы товаров", "Правила по группам", "Экзамен планов", "Разметка стилей", "Проверка мешей", "Проверка вырезок", "Некорректные планы",
  "Справка", "Инструкция для программиста", "Как завести партнёра",
  "Владелец", "полный доступ ·", "Выйти",
  "‹ Проверка мешей", "#7 · Стул Остин, дуб", "Hoff · попытка 1", "ждёт проверки", "✓ Ок", "✕ Брак", "Что не так", "Опишите брак",
  "Товар", "нет данных магазина", "Товара нет в снимке Hoff от 30 дек. «Ок» и «Брак» ставить можно.", "Цена", "Наличие", "Габариты",
  "Путь в 3D", "Нет данных магазина",
  "История", "Отметок ещё не было.",
];

const копия = (): NetDannyhVhod => structuredClone(NETDANNYH_VHOD);
const глубокоЗамороженный = <T,>(x: T): T => {
  if (x && typeof x === "object") { for (const v of Object.values(x)) глубокоЗамороженный(v); Object.freeze(x); }
  return x;
};

describe("Z3119 · состояние netdannyh карточки меша: данные и ожидаемый вид", () => {
  it("видимый текст — ровно строки состояния из izvlecheno.json, в том же порядке", () => {
    expect(IZVLECHENO).toHaveLength(43);
    expect(netDannyh().tekst).toEqual(IZVLECHENO);
  });

  it("шапка карточки: возврат, номер и название, магазин и попытка, статус", () => {
    const v = netDannyh();
    expect([v.nazad, v.zagolovok, v.podpis, v.status]).toEqual(["‹ Проверка мешей", "#7 · Стул Остин, дуб", "Hoff · попытка 1", "ждёт проверки"]);
    expect(v.chto_ne_tak).toEqual({ podpis: "Что не так", podskazka: "Опишите брак" });
  });

  it("блок «Товар»: пометка и пояснение со снимком, три поля — прочерки; «Путь в 3D» и «История» без данных", () => {
    const v = netDannyh();
    expect(v.tovar.pomet).toBe("нет данных магазина");
    expect(v.tovar.poyasnenie).toBe("Товара нет в снимке Hoff от 30 дек. «Ок» и «Брак» ставить можно.");
    expect(v.tovar.polya).toEqual([{ podpis: "Цена", znachenie: "—" }, { podpis: "Наличие", znachenie: "—" }, { podpis: "Габариты", znachenie: "—" }]);
    expect(v.put_v_3d).toEqual({ zagolovok: "Путь в 3D", tekst: "Нет данных магазина" });
    expect(v.istoriya).toEqual({ zagolovok: "История", pusto: "Отметок ещё не было.", zapisi: [] });
  });

  it("«Ок» и «Брак» доступны даже без данных магазина", () => {
    expect(netDannyh().knopki).toEqual({ ok: "✓ Ок", brak: "✕ Брак", dostupny: true });
  });

  it("меню: три группы, 18 пунктов, текущий — ровно один, «Проверка мешей»; возврат назван по нему", () => {
    const v = netDannyh();
    expect(v.menyu.gruppy.map((g) => [g.nazvanie, g.punkty.length])).toEqual([["Админ", 8], ["Каталог", 8], ["Справка", 2]]);
    expect(v.menyu.gruppy.flatMap((g) => g.punkty).filter((p) => p.tekushchij).map((p) => p.nazvanie)).toEqual(["Проверка мешей"]);
    expect(v.menyu.akkaunt).toEqual({ imya: "Владелец", dostup: "полный доступ", vyhod: "Выйти" });
  });

  it("предсказуемость: тот же вход даёт тот же вид; вход не меняется; вид не делит ссылок со входом", () => {
    const vhod = глубокоЗамороженный(копия());   // запись во вход упала бы здесь
    expect(netDannyh(vhod)).toEqual(netDannyh(vhod));
    expect(netDannyh(vhod)).toEqual(netDannyh());
    expect(vhod).toEqual(NETDANNYH_VHOD);
    const a = netDannyh(); a.tovar.polya.push({ podpis: "лишнее", znachenie: "x" }); a.menyu.gruppy[0]!.punkty[0]!.nazvanie = "Сломано";
    expect(netDannyh().tovar.polya).toHaveLength(3);
    expect(netDannyh().menyu.gruppy[0]!.punkty[0]!.nazvanie).toBe("Обзор");
    expect(MENYU_ADMINA[0]!.punkty[0]).toBe("Обзор");
  });

  it("другие входные — другой, заранее известный вид: другой магазин, снимок, попытка, статус и история из двух отметок", () => {
    const vhod = копия();
    vhod.nomer = 12; vhod.nazvanie = "Кресло Лофт"; vhod.magazin = "Divan.ru"; vhod.popytka = 3; vhod.status = "брак · переделка 2 из 3";
    vhod.snimok = { tovar_est: false, ot: "29 дек" };
    vhod.istoriya = [{ tekst: "✕ Брак — «спинка кривая»", kogda: "28 дек 14:02 · Проверяющий" }, { tekst: "Переделка 1 из 3 — готово", kogda: "29 дек 06:15 · конвейер" }];
    const v = netDannyh(vhod);
    expect([v.zagolovok, v.podpis, v.status]).toEqual(["#12 · Кресло Лофт", "Divan.ru · попытка 3", "брак · переделка 2 из 3"]);
    expect(v.tovar.poyasnenie).toBe("Товара нет в снимке Divan.ru от 29 дек. «Ок» и «Брак» ставить можно.");
    expect(v.istoriya.pusto).toBeNull();
    expect(v.istoriya.zapisi).toHaveLength(2);
    expect(v.tekst.slice(-5)).toEqual(["История", "✕ Брак — «спинка кривая»", "28 дек 14:02 · Проверяющий", "Переделка 1 из 3 — готово", "29 дек 06:15 · конвейер"]);
    expect(v.tekst).not.toContain("Отметок ещё не было.");
    expect(v.tekst).not.toContain("Hoff · попытка 1");
  });

  it("товар есть в снимке — это обычная карточка, а не «нет данных»: ошибка", () => {
    const vhod = копия(); vhod.snimok.tovar_est = true;
    expect(() => netDannyh(vhod)).toThrow(/обычная карточка/);
  });

  it("товара нет в снимке, но поле заполнено — противоречие: ошибка называет поле", () => {
    for (const [поле, значение] of [["cena", "54 990 ₽"], ["nalichie", "есть"], ["gabarity", "180 × 95 × 84 см"]] as const) {
      const vhod = копия(); vhod.tovar[поле] = значение;
      expect(() => netDannyh(vhod)).toThrow(new RegExp(`заполнено: ${поле}`));
    }
    const два = копия(); два.tovar.cena = "1 ₽"; два.tovar.nalichie = "есть";
    expect(() => netDannyh(два)).toThrow(/заполнено: cena, nalichie/);
  });

  it("противоречивые входные отвергаются: номер и попытка не целые положительные, нет текущего пункта меню", () => {
    const a = копия(); a.nomer = 0;
    expect(() => netDannyh(a)).toThrow(/Номер меша 0/);
    const b = копия(); b.popytka = 1.5;
    expect(() => netDannyh(b)).toThrow(/Попытка 1.5/);
    const c = копия(); c.tekushchij = "Корзина";
    expect(() => netDannyh(c)).toThrow(/Нет пункта меню «Корзина»/);
  });

  it("в данных нет настоящих людей, адресов и ключей: ни почты, ни телефона, ни ссылки, ни токена", () => {
    const всё = JSON.stringify([NETDANNYH_VHOD, netDannyh()]);
    expect(всё).not.toMatch(/@|https?:|\+?\d[\d\s()-]{9,}\d|token|secret|ключ|пароль|password/i);
  });
});
