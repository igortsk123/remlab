import { describe, expect, it } from "vitest";
import { normalizePhone } from "@/lib/lk/phone";
import { VHOD_FORMA_OSHIBKA_EXPECTED, VHOD_FORMA_OSHIBKA_INPUT, VHOD_TEXT, buildVhodForma, phoneProblem, type VhodFormaView } from "./fixtures/lk/vhod/forma-oshibka";

// Z3144 (план Астры №841, тип А): данные состояния «Форма: номер не подходит» экрана «Вход в Админ». Без браузера и базы: чистая функция из ввода в вид.

// Видимый текст макета vozdukh/vhod, состояние forma-oshibka (sverka-en-dannye/izvlecheno.json) + значение поля «+7 900 123-4» и подсказка поля.
const MAKET_TEXTS = [
  "R", "RemLab Админ", "Вход в «Админ»", "Пришлём код в Телеграм", "Телефон", "Проверьте номер: он должен быть вида +7 900 123-45-67.", "Получить код в Телеграме",
  "Войти постоянным кодом", "Вход для партнёров", "Нет доступа? Попросите подключить ваш телефон.", "Макет · данные условные",
  "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.", "Подсказка", "+7 900 123-4", "+7 900 123-45-67",
];
// из вида убраны служебные значения, которых на экране нет как слов: тип поля
const strings = (v: unknown): string[] => (typeof v === "string" ? [v] : Array.isArray(v) ? v.flatMap(strings) : v && typeof v === "object" ? Object.values(v).flatMap(strings) : []);
const words = (v: VhodFormaView) => strings(v).filter((s) => s !== "tel" && s !== "alert");

describe("Вход в Админ · состояние forma-oshibka (номер не подходит)", () => {
  it("из ввода макета «+7 900 123-4» собирается ровно тот вид, что записан литералом", () => {
    expect(buildVhodForma(VHOD_FORMA_OSHIBKA_INPUT)).toEqual(VHOD_FORMA_OSHIBKA_EXPECTED);
  });

  it("слова совпадают с макетом в обе стороны: лишнего в виде нет, из макета ничего не потеряно", () => {
    const got = new Set(words(buildVhodForma(VHOD_FORMA_OSHIBKA_INPUT)));
    const maket = new Set(MAKET_TEXTS);
    expect([...got].filter((s) => !maket.has(s))).toEqual([]);
    expect([...maket].filter((s) => !got.has(s))).toEqual([]);
  });

  it("ошибка: поле помечено невалидным, под ним строка role=alert, значение оставлено как ввели, кнопка активна", () => {
    const v = buildVhodForma(VHOD_FORMA_OSHIBKA_INPUT);
    expect(v.phone.invalid).toBe(true);
    expect(v.phone.value).toBe("+7 900 123-4");
    expect(v.error).toEqual({ role: "alert", text: VHOD_TEXT.badPhone });
    expect(v.submit).toEqual({ label: "Получить код в Телеграме", disabled: false });
  });

  it("разные негодные вводы дают ту же ошибку, а значение поля не меняется", () => {
    for (const bad of ["+7 900 123-4", "900", "abc", "+7 900 123-45", "+7 900 123-45-678", "+1 900 123-45-67", "8 800", "+7 (900) 123-45", "9".repeat(41)]) {
      const v = buildVhodForma({ phoneText: bad });
      expect(v.error, bad).toEqual({ role: "alert", text: VHOD_TEXT.badPhone });
      expect(v.phone, bad).toMatchObject({ value: bad, invalid: true });
    }
  });

  it("пустое поле и одни пробелы — своя ошибка «Введите номер телефона.»", () => {
    for (const empty of ["", " ", "   ", "\t"]) {
      const v = buildVhodForma({ phoneText: empty });
      expect(v.error, JSON.stringify(empty)).toEqual({ role: "alert", text: VHOD_TEXT.emptyPhone });
      expect(v.phone.invalid).toBe(true);
    }
    expect(VHOD_TEXT.emptyPhone).not.toBe(VHOD_TEXT.badPhone);
  });

  it("годный номер — ошибки нет, поле не красное, значение приведено к «+7 900 123-45-67»", () => {
    for (const ok of ["+7 900 123-45-67", "8 900 123 45 67", "9001234567", "+7 (900) 123-45-67", "79001234567"]) {
      const v = buildVhodForma({ phoneText: ok });
      expect(v.error, ok).toBeNull();
      expect(v.phone, ok).toMatchObject({ value: "+7 900 123-45-67", invalid: false });
    }
  });

  it("правило «годен ли номер» — боевое: решение фикстуры совпадает с normalizePhone на наборе вводов", () => {
    const inputs = ["+7 900 123-4", "+7 900 123-45-67", "8 900 123 45 67", "9001234567", "900123456", "12345678901", "7900123456", "", "  ", "+7 900 1234567 8"];
    for (const s of inputs) {
      const good = s.trim() !== "" && normalizePhone(s) !== null;
      expect(phoneProblem(s) === null, JSON.stringify(s)).toBe(good);
      expect(buildVhodForma({ phoneText: s }).phone.invalid, JSON.stringify(s)).toBe(!good);
    }
  });

  it("остальное на экране не зависит от ввода: шапка, подсказка, ссылки, «Нет доступа?», «данные условные»", () => {
    const base = buildVhodForma(VHOD_FORMA_OSHIBKA_INPUT);
    for (const s of ["", "900", "+7 900 123-45-67"]) {
      const v = buildVhodForma({ phoneText: s });
      expect({ ...v, phone: null, error: null }).toEqual({ ...base, phone: null, error: null });
    }
    expect(base.links).toEqual(["Войти постоянным кодом", "Вход для партнёров"]);
    expect(base.tip.expanded).toBe(false);
  });

  it("чистота: вход не меняется, повтор даёт то же самое, вид не делит объекты с литералом", () => {
    const frozen = { phoneText: "+7 900 123-4" };
    const a = buildVhodForma(frozen);
    const b = buildVhodForma(frozen);
    expect(frozen).toEqual({ phoneText: "+7 900 123-4" });
    expect(a).toEqual(b);
    a.links.push("ЛИШНЕЕ");
    a.error!.text = "ИЗМЕНЕНО";
    expect(buildVhodForma(VHOD_FORMA_OSHIBKA_INPUT).links).toHaveLength(2);
    expect(buildVhodForma(VHOD_FORMA_OSHIBKA_INPUT).error!.text).toBe(VHOD_TEXT.badPhone);
    expect(VHOD_FORMA_OSHIBKA_EXPECTED.links).toHaveLength(2);
  });

  it("данные условные: только образец номера из подсказки поля, ссылок и секретов нет", () => {
    const text = JSON.stringify([VHOD_FORMA_OSHIBKA_INPUT, VHOD_FORMA_OSHIBKA_EXPECTED]);
    expect(VHOD_FORMA_OSHIBKA_EXPECTED.demo).toBe("Макет · данные условные");
    expect(text).not.toMatch(/@|https?:|\/\/|token|secret|password|passwd|api[_-]?key|bearer|\d{11,}/i);
    expect(VHOD_FORMA_OSHIBKA_INPUT.phoneText.replace(/\D/g, "").length).toBeLessThan(10);
  });
});
