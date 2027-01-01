import { describe, expect, it } from "vitest";
import { MENYU_KABINETA, P_FORMA_VHOD, pForma, rubli, type PFormaVhod } from "./fixtures/lk/m7/p-forma";

// Z3126 (план Астры №616, тип А): данные состояния «p-forma» экрана «Подписка» (M7). Что держим: (1) видимый текст вида — ровно строки состояния из `izvlecheno.json` (ключ m7),
// (2) числа и подписи собираются из входных (итог «200 × 150 ₽ = 30 000 ₽», «январь 2027»), (3) вид предсказуем: тот же вход → тот же вид, вход не меняется, другие входные → другой заранее известный вид,
// (4) «p-forma» не путается с готовой формой (число для счёта годится) и с неверными другими полями — ошибка, (5) в данных нет настоящих людей, адресов и ключей (почта — только из зоны .example).

/** Строки 1–38 состояния `p-forma` из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ m7): логотип-буква «R» (0), служебные «Макет · данные условные», «Меню» (39, 40) и подсказки «?» (41–50) — не экран. */
const IZVLECHENO: string[] = [
  "RemLab Кабинет",
  "Работа", "Задания", "Подключение сайта", "Компания",
  "Деньги", "Лимит", "История", "Отчёт", "Возврат остатка", "Отчёт для акта", "Месячный акт", "Подписка", "Доход по ссылкам",
  "Справка", "Инструкция для программиста", "Проверка подключения",
  "ООО «Мебель-Юг» (условно)", "Анна К. · администратор ·", "Выйти",
  "Подписка", "Счёт каждый месяц — без повторного оформления.", "Оформить подписку",
  "Планировок в месяц", "200 × 150 ₽ = 30 000 ₽ в месяц",
  "Число для счёта", "Число от 1 до 28.", "Первый счёт", "январь 2027", "Почта для счетов", "anna@romashka.example", "Организация или ИП", "ООО «Ромашка»", "ИНН", "КПП",
  "Отмена", "Оформить подписку", "Не хватает: число месяца от 1 до 28.",
];

const копия = (): PFormaVhod => structuredClone(P_FORMA_VHOD);
const глубокоЗамороженный = <T,>(x: T): T => {
  if (x && typeof x === "object") { for (const v of Object.values(x)) глубокоЗамороженный(v); Object.freeze(x); }
  return x;
};

describe("Z3126 · состояние p-forma экрана «Подписка»: данные и ожидаемый вид", () => {
  it("видимый текст — ровно строки состояния из izvlecheno.json, в том же порядке", () => {
    expect(IZVLECHENO).toHaveLength(38);
    expect(pForma().tekst).toEqual(IZVLECHENO);
  });

  it("поля формы: значения, красная подпись только у «Числа для счёта», почта и организация — во всю ширину", () => {
    const v = pForma();
    expect(v.karta.polya.map((p) => [p.podpis, p.znachenie, p.oshibka ?? null, p.vo_vsyu_shirinu])).toEqual([
      ["Планировок в месяц", "200", null, false], ["Число для счёта", "31", "Число от 1 до 28.", false], ["Первый счёт", "январь 2027", null, false],
      ["Почта для счетов", "anna@romashka.example", null, true], ["Организация или ИП", "ООО «Ромашка»", null, true], ["ИНН", "7700000000", null, false], ["КПП", "770001001", null, false],
    ]);
    expect(v.karta.polya.filter((p) => p.oshibka)).toHaveLength(1);
  });

  it("итог считается из входных: 200 × 150 ₽ = 30 000 ₽ в месяц", () => {
    expect(pForma().karta.itog).toBe("200 × 150 ₽ = 30 000 ₽ в месяц");
    expect(P_FORMA_VHOD.forma.kolvo).toBe("200");
    expect(P_FORMA_VHOD.tsena_za_plan).toBe(150);
  });

  it("кнопка «Оформить подписку» неактивна, причина названа; «Отмена» на месте", () => {
    expect(pForma().knopki).toEqual({ otmena: "Отмена", oformit: { podpis: "Оформить подписку", dostupna: false }, pochemu: "Не хватает: число месяца от 1 до 28." });
  });

  it("подсказки «?» — не на экране, но в данных: пять, по полям, как в макете", () => {
    expect(pForma().podskazki).toEqual([
      { k: "Оформить подписку", tekst: "Оплачивать не обязательно: пока счёт не оплачен, ничего не меняется. Отменить можно в любой момент." },
      { k: "Планировок в месяц", tekst: "Чем больше в месяц, тем дешевле каждая." },
      { k: "Число для счёта", tekst: "От 1 до 28. Если выпало на выходной — счёт в ближайший рабочий день." },
      { k: "ИНН", tekst: "10 или 12 цифр." },
      { k: "КПП", tekst: "Не обязательно." },
    ]);
    for (const п of pForma().podskazki) expect(pForma().tekst).not.toContain(п.tekst);
  });

  it("меню: три группы, 13 пунктов, текущий — ровно один, «Подписка»; шапка — компания и аккаунт", () => {
    const v = pForma();
    expect(v.menyu.gruppy.map((g) => [g.nazvanie, g.punkty.length])).toEqual([["Работа", 3], ["Деньги", 8], ["Справка", 2]]);
    expect(v.menyu.gruppy.flatMap((g) => g.punkty).filter((p) => p.tekushchij).map((p) => p.nazvanie)).toEqual(["Подписка"]);
    expect(v.shapka).toEqual({ logo: "RemLab Кабинет", kompaniya: "ООО «Мебель-Юг» (условно)", akkaunt: "Анна К. · администратор ·", vyhod: "Выйти" });
  });

  it("предсказуемость: тот же вход даёт тот же вид; вход не меняется; вид не делит ссылок со входом", () => {
    const vhod = глубокоЗамороженный(копия());   // запись во вход упала бы здесь
    expect(pForma(vhod)).toEqual(pForma(vhod));
    expect(pForma(vhod)).toEqual(pForma());
    expect(vhod).toEqual(P_FORMA_VHOD);
    const a = pForma(); a.karta.polya.push({ podpis: "лишнее", znachenie: "x", vo_vsyu_shirinu: false }); a.podskazki.length = 0; a.menyu.gruppy[0]!.punkty[0]!.nazvanie = "Сломано";
    expect(pForma().karta.polya).toHaveLength(7);
    expect(pForma().podskazki).toHaveLength(5);
    expect(pForma().menyu.gruppy[0]!.punkty[0]!.nazvanie).toBe("Задания");
    expect(MENYU_KABINETA[0]!.punkty[0]).toBe("Задания");
  });

  it("другие входные — другой, заранее известный вид: 250 × 140 ₽, число для счёта 0, февраль 2027, другая организация, ИНН из 12 цифр, КПП пустой", () => {
    const vhod = копия();
    vhod.forma = { kolvo: "250", den: "0", pervyj_schet: { mesyac: 2, god: 2027 }, pochta: "boris@primer.test", organizaciya: "ИП Пример", inn: "770000000000", kpp: "" };
    vhod.tsena_za_plan = 140;
    const v = pForma(vhod);
    expect(v.karta.itog).toBe("250 × 140 ₽ = 35 000 ₽ в месяц");
    expect(v.karta.polya.map((p) => p.znachenie)).toEqual(["250", "0", "февраль 2027", "boris@primer.test", "ИП Пример", "770000000000", ""]);
    expect(v.tekst).toContain("250 × 140 ₽ = 35 000 ₽ в месяц");
    expect(v.tekst).toContain("февраль 2027");
    expect(v.tekst).toContain("ИП Пример");
    expect(v.tekst).not.toContain("январь 2027");
    expect(v.tekst).not.toContain("anna@romashka.example");
    expect(v.tekst.slice(-3)).toEqual(["Отмена", "Оформить подписку", "Не хватает: число месяца от 1 до 28."]);
    const вне = копия(); вне.forma.den = "29";
    expect(pForma(вне).karta.polya[1]!.oshibka).toBe("Число от 1 до 28.");
  });

  it("число для счёта годится (1 и 28, 15) — форма готова, это не p-forma: ошибка с числом", () => {
    for (const день of ["1", "15", "28"]) {
      const vhod = копия(); vhod.forma.den = день;
      expect(() => pForma(vhod), день).toThrow(new RegExp(`Число для счёта ${день} годится`));
    }
  });

  it("число для счёта не число из 1–3 цифр (пусто, буквы, минус, четыре цифры) — такого состояния в макете нет", () => {
    for (const den of ["", "ab", "-5", "1000", "3,5"]) {
      const vhod = копия(); vhod.forma.den = den;
      expect(() => pForma(vhod), JSON.stringify(den)).toThrow(/не число из 1–3 цифр/);
    }
  });

  it("неверно что-то кроме числа для счёта — ошибка, а не «p-forma»: планировки, цена, месяц, ИНН, КПП, организация, меню", () => {
    const a = копия(); a.forma.kolvo = "";
    expect(() => pForma(a)).toThrow(/Число планировок/);
    const b = копия(); b.forma.kolvo = "0";
    expect(() => pForma(b)).toThrow(/Число планировок/);
    const c = копия(); c.tsena_za_plan = 0;
    expect(() => pForma(c)).toThrow(/Цена планировки/);
    const d = копия(); d.forma.pervyj_schet = { mesyac: 13, god: 2027 };
    expect(() => pForma(d)).toThrow(/не месяц и год/);
    const e = копия(); e.forma.inn = "123";
    expect(() => pForma(e)).toThrow(/ИНН «123»/);
    const f = копия(); f.forma.kpp = "12";
    expect(() => pForma(f)).toThrow(/КПП «12»/);
    const g = копия(); g.forma.organizaciya = "   ";
    expect(() => pForma(g)).toThrow(/Организация пуста/);
    const h = копия(); h.tekushchij = "Корзина";
    expect(() => pForma(h)).toThrow(/Нет пункта меню «Корзина»/);
  });

  it("настоящих людей в данных нет: почта — только из зоны .example/.test/.invalid, иначе ошибка", () => {
    const vhod = копия(); vhod.forma.pochta = "anna@gmail.com";
    expect(() => pForma(vhod)).toThrow(/зарезервированной зоны/);
    const без = копия(); без.forma.pochta = "не почта";
    expect(() => pForma(без)).toThrow(/зарезервированной зоны/);
    expect(P_FORMA_VHOD.forma.pochta).toMatch(/\.example$/);
  });

  it("в данных нет ключей, токенов, телефонов и ссылок", () => {
    const всё = JSON.stringify([P_FORMA_VHOD, pForma()]);
    expect(всё).not.toMatch(/https?:|\+\d|token|secret|password|api[_-]?key|rl_(live|test)/i);   // «ключ» не ищем: в меню есть «Подключение сайта»
  });

  it("rubli(): тысячи — обычным пробелом, без знаков", () => {
    expect([0, 7, 999, 1000, 30000, 1234567].map(rubli)).toEqual(["0", "7", "999", "1 000", "30 000", "1 234 567"]);
  });
});
