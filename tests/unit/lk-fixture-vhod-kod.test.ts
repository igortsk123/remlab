import { describe, expect, it } from "vitest";
import { KOD_VHOD, kod, type KodVhod } from "./fixtures/lk/vhod/kod";

// Z3146 (план Астры №844, тип А): данные состояния «kod» страницы «Вход в Админ» (шаг «Код из Телеграма»). Что держим: (1) видимый текст вида — ровно строки состояния из `izvlecheno.json`
// (ключ vhod), (2) вид выводится из входных данных: тот же вход → тот же вид, вход не меняется, другие входные → другой заранее известный вид, (3) «kod» не путается с «kod-oshibka»
// (неверный код), «kod-blok» (заблокирован вход) и состоянием «таймер вышел» — ошибка, (4) в данных нет настоящих людей: номер только из условного диапазона макета.

/** Строки 1–9 состояния `kod` из `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ vhod): буква-логотип «R» (0), «Макет · данные условные» (10), подсказка «?» (11, 12) — не экран.
 *  Телефон в подписи «Отправили на +7 …» извлечение отдельной строкой не берёт. */
const IZVLECHENO: string[] = [
  "RemLab Админ", "Код из Телеграма", "Отправили на", "Открыть бота", "Код", "Войти", "Ещё раз — через 42 с", "Изменить номер", "Войти постоянным кодом",
];
/** Строка 13 состояния: образец в пустом поле «Код» (`placeholder`). */
const OBRAZEC_POLYA = "6 цифр";

const kopiya = (): KodVhod => structuredClone(KOD_VHOD);
const glubokoZamorozhennyj = <T,>(x: T): T => {
  if (x && typeof x === "object") { for (const v of Object.values(x)) glubokoZamorozhennyj(v); Object.freeze(x); }
  return x;
};

describe("Z3146 · состояние kod страницы «Вход в Админ»: данные и ожидаемый вид", () => {
  it("видимый текст — ровно строки состояния из izvlecheno.json, в том же порядке; образец поля — строка 13", () => {
    expect(IZVLECHENO).toHaveLength(9);
    expect(kod().tekst).toEqual(IZVLECHENO);
    expect(kod().pole.primer).toBe(OBRAZEC_POLYA);
    expect(kod().sostoyanie).toBe("kod");   // K37: поле подменено на «kod-blok» приведением типа
  });

  it("подпись «Отправили на» + телефон; заголовок и «Открыть бота» как в макете", () => {
    const v = kod();
    expect(v.podpis).toEqual({ tekst: "Отправили на", telefon: "+7 900 123-45-67" });
    expect([v.brand, v.zagolovok, v.bot.podpis]).toEqual([{ znak: "R", nazvanie: "RemLab Админ" }, "Код из Телеграма", "Открыть бота"]);
    expect(v.tekst).not.toContain("+7 900 123-45-67");
  });

  it("поле «Код»: пустое, не более 6 знаков, цифровая клавиатура, без ошибки; кнопка «Войти» активна", () => {
    const v = kod();
    expect(v.pole).toEqual({ podpis: "Код", znachenie: "", primer: "6 цифр", maks_znakov: 6, klaviatura: "numeric", oshibka: false });
    expect(v.voyti).toEqual({ podpis: "Войти", aktivna: true });
  });

  it("повтор: «Ещё раз — через 42 с» — строка состояния; ссылки «Изменить номер» и «Войти постоянным кодом»; ссылки «Отправить код ещё раз» ещё нет", () => {
    const v = kod();
    expect(v.povtor).toEqual({ tekst: "Ещё раз — через 42 с", rol: "status" });
    expect(v.ssylki).toEqual(["Изменить номер", "Войти постоянным кодом"]);
    expect(v.tekst).not.toContain("Отправить код ещё раз");
  });

  it("подсказка «?» — в данных, но не в видимом тексте", () => {
    const v = kod();
    expect(v.podskazka).toBe("Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код.");
    expect(v.tekst).not.toContain(v.podskazka);
  });

  it("предсказуемость: тот же вход даёт тот же вид; вход не меняется; вид не делит ссылок со входом", () => {
    const vhod = glubokoZamorozhennyj(kopiya());   // запись во вход упала бы здесь
    expect(kod(vhod)).toEqual(kod(vhod));
    expect(kod(vhod)).toEqual(kod());
    expect(vhod).toEqual(KOD_VHOD);
    const a = kod(); a.ssylki.push("лишнее"); a.tekst.length = 0; a.podpis.telefon = "сломано";
    expect(kod().ssylki).toHaveLength(2);
    expect(kod().tekst).toHaveLength(9);
    expect(kod().podpis.telefon).toBe("+7 900 123-45-67");
  });

  it("другие входные — другой, заранее известный вид: другой номер и другой таймер попадают только в подпись и строку повтора", () => {
    const vhod = kopiya(); vhod.telefon = "+7 900 123-00-11"; vhod.sekund_do_povtora = 7;
    const v = kod(vhod);
    expect(v.podpis.telefon).toBe("+7 900 123-00-11");
    expect(v.povtor.tekst).toBe("Ещё раз — через 7 с");
    expect(v.sostoyanie).toBe("kod");
    expect(v.tekst).toEqual(IZVLECHENO.map((s) => (s === "Ещё раз — через 42 с" ? "Ещё раз — через 7 с" : s)));
    expect(kod({ ...kopiya(), sekund_do_povtora: 1 }).povtor.tekst).toBe("Ещё раз — через 1 с");
  });

  it("неверный код — это «kod-oshibka», вход заблокирован — «kod-blok»: ошибка, а не «kod»", () => {
    const a = kopiya(); a.kod_neverny = true;
    expect(() => kod(a)).toThrow(/kod-oshibka/);
    const b = kopiya(); b.vhod_zablokirovan = true;
    expect(() => kod(b)).toThrow(/kod-blok/);
    const c = kopiya(); c.vhod_zablokirovan = true; c.kod_neverny = true;
    expect(() => kod(c)).toThrow(/kod-blok/);   // блокировка важнее: слишком много неверных кодов
  });

  it("в поле уже что-то набрано — такого состояния в макете нет: ошибка", () => {
    for (const vvedeno of ["1", "123456", "abc"]) {
      const vhod = kopiya(); vhod.vvedeno = vvedeno;
      expect(() => kod(vhod), vvedeno).toThrow(/уже что-то набрано/);
    }
  });

  it("таймер вышел или сломан (0, отрицательный, дробный, не число) — появилась бы ссылка «Отправить код ещё раз», это не «kod»: ошибка", () => {
    for (const sek of [0, -1, 0.5, Number.NaN]) {
      const vhod = kopiya(); vhod.sekund_do_povtora = sek;
      expect(() => kod(vhod), String(sek)).toThrow(/таймер вышел/);
    }
  });

  it("номер не подходит или не из условного диапазона «+7 900 123-xx-xx» — ошибка (настоящих людей в данных нет)", () => {
    for (const telefon of ["+7 900 123-4", "89001234567", ""]) {
      const vhod = kopiya(); vhod.telefon = telefon;
      expect(() => kod(vhod), JSON.stringify(telefon)).toThrow(/не вида \+7 900 123-45-67/);
    }
    for (const telefon of ["+7 916 555-12-34", "+7 900 124-45-67", "+7 901 123-45-67"]) {
      const vhod = kopiya(); vhod.telefon = telefon;
      expect(() => kod(vhod), telefon).toThrow(/не из условного диапазона/);
    }
    expect(KOD_VHOD.telefon).toMatch(/^\+7 900 123-\d{2}-\d{2}$/);
  });

  it("в данных нет кодов, токенов, ключей, ссылок и почты", () => {
    const vse = JSON.stringify([KOD_VHOD, kod()]);
    expect(vse).not.toMatch(/https?:|@|token|secret|password|api[_-]?key|rl_(live|test)/i);
    expect(vse).not.toMatch(/\b\d{6}\b/);   // шестизначного кода нет
  });
});
