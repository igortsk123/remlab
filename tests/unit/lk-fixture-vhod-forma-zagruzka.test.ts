import { describe, expect, it } from "vitest";
import { FORMA_ZAGRUZKA_VHOD, formaZagruzka, type FormaZagruzkaVhod } from "./fixtures/lk/vhod/forma-zagruzka";

// Z3138 (план Астры №832, тип А): данные состояния «forma-zagruzka» страницы «Вход в Админ». Что держим: (1) видимый текст вида — ровно строки состояния из `izvlecheno.json` (ключ vhod),
// (2) вид выводится из входных данных: тот же вход → тот же вид, вход не меняется, другой телефон → другое значение поля, (3) «forma-zagruzka» не путается с обычной формой
// (запрос не идёт) и с формой с ошибкой (номер не подходит) — ошибка, (4) в данных нет настоящих людей: номер только из условного диапазона макета.

/** Строки 1–8 состояния `forma-zagruzka` из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ vhod): буква-логотип «R» (0), «Макет · данные условные» (9) и подсказка «?» (10, 11) — не экран. */
const IZVLECHENO: string[] = [
  "RemLab Админ", "Вход в «Админ»", "Пришлём код в Телеграм", "Телефон", "Отправляем…", "Войти постоянным кодом", "Вход для партнёров", "Нет доступа? Попросите подключить ваш телефон.",
];

const kopiya = (): FormaZagruzkaVhod => structuredClone(FORMA_ZAGRUZKA_VHOD);
const glubokoZamorozhennyj = <T,>(x: T): T => {
  if (x && typeof x === "object") { for (const v of Object.values(x)) glubokoZamorozhennyj(v); Object.freeze(x); }
  return x;
};

describe("Z3138 · состояние forma-zagruzka страницы «Вход в Админ»: данные и ожидаемый вид", () => {
  it("видимый текст — ровно строки состояния из izvlecheno.json, в том же порядке", () => {
    expect(IZVLECHENO).toHaveLength(8);
    expect(formaZagruzka().tekst).toEqual(IZVLECHENO);
  });

  it("поле «Телефон»: значение — то, что набрано; образец в поле — из макета; это телефонное поле без ошибки", () => {
    expect(formaZagruzka().pole).toEqual({ podpis: "Телефон", znachenie: "+7 900 123-45-67", primer: "+7 900 123-45-67", tip: "tel", oshibka: false });
    expect(formaZagruzka().tekst).not.toContain("+7 900 123-45-67");   // значение поля в видимый текст извлечения не входит
  });

  it("кнопка: «Отправляем…», занята и неактивна; вместо обычной «Получить код в Телеграме»", () => {
    const k = formaZagruzka().knopka;
    expect(k).toEqual({ podpis: "Отправляем…", zanyata: true, otklyuchena: true, vmesto: "Получить код в Телеграме" });
    expect(formaZagruzka().tekst).not.toContain("Получить код в Телеграме");
  });

  it("ссылки «Войти постоянным кодом» и «Вход для партнёров» и строка «Нет доступа?» остаются на месте", () => {
    const v = formaZagruzka();
    expect(v.ssylki).toEqual(["Войти постоянным кодом", "Вход для партнёров"]);
    expect(v.net_dostupa).toBe("Нет доступа? Попросите подключить ваш телефон.");
  });

  it("подсказка «?» — в данных, но не в видимом тексте; заголовок и подпись как в макете", () => {
    const v = formaZagruzka();
    expect(v.podskazka).toBe("Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.");
    expect(v.tekst).not.toContain(v.podskazka);
    expect([v.brand, v.zagolovok, v.podpis]).toEqual([{ znak: "R", nazvanie: "RemLab Админ" }, "Вход в «Админ»", "Пришлём код в Телеграм"]);
  });

  it("предсказуемость: тот же вход даёт тот же вид; вход не меняется; вид не делит ссылок со входом", () => {
    const vhod = glubokoZamorozhennyj(kopiya());   // запись во вход упала бы здесь
    expect(formaZagruzka(vhod)).toEqual(formaZagruzka(vhod));
    expect(formaZagruzka(vhod)).toEqual(formaZagruzka());
    expect(vhod).toEqual(FORMA_ZAGRUZKA_VHOD);
    const a = formaZagruzka(); a.ssylki.push("лишнее"); a.tekst.length = 0; a.pole.znachenie = "сломано";
    expect(formaZagruzka().ssylki).toHaveLength(2);
    expect(formaZagruzka().tekst).toHaveLength(8);
    expect(formaZagruzka().pole.znachenie).toBe("+7 900 123-45-67");
  });

  it("другие входные — другой, заранее известный вид: другой условный номер попадает в значение поля и только туда", () => {
    const vhod = kopiya(); vhod.telefon = "+7 900 123-00-11";
    const v = formaZagruzka(vhod);
    expect(v.pole.znachenie).toBe("+7 900 123-00-11");
    expect(v.pole.primer).toBe("+7 900 123-45-67");
    expect(v.tekst).toEqual(IZVLECHENO);
    expect(v.knopka.podpis).toBe("Отправляем…");
  });

  it("запрос не идёт — это обычная форма, а не «Отправляем…»: ошибка", () => {
    const vhod = kopiya(); vhod.zapros_idet = false;
    expect(() => formaZagruzka(vhod)).toThrow(/обычная форма/);
  });

  it("номер не подходит (форма с ошибкой) — ошибка, а не «Отправляем…»: коротко, без «+7», без пробелов, буквы, пусто", () => {
    for (const telefon of ["+7 900 123-4", "89001234567", "+79001234567", "+7 900 123-45-6a", "", "   "]) {
      const vhod = kopiya(); vhod.telefon = telefon;
      expect(() => formaZagruzka(vhod), JSON.stringify(telefon)).toThrow(/не вида \+7 900 123-45-67/);
    }
  });

  it("настоящих людей в данных нет: номер не из условного диапазона «+7 900 123-xx-xx» — ошибка", () => {
    for (const telefon of ["+7 916 555-12-34", "+7 900 124-45-67", "+7 901 123-45-67"]) {
      const vhod = kopiya(); vhod.telefon = telefon;
      expect(() => formaZagruzka(vhod), telefon).toThrow(/не из условного диапазона/);
    }
    expect(FORMA_ZAGRUZKA_VHOD.telefon).toMatch(/^\+7 900 123-\d{2}-\d{2}$/);
  });

  it("в данных нет кодов, токенов, ключей, ссылок и почты", () => {
    const vse = JSON.stringify([FORMA_ZAGRUZKA_VHOD, formaZagruzka()]);
    expect(vse).not.toMatch(/https?:|@|token|secret|password|api[_-]?key|rl_(live|test)/i);
    expect(vse).not.toMatch(/\b\d{6}\b/);   // шестизначного кода нет
  });
});
