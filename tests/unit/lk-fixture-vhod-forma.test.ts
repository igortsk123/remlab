import { describe, expect, it } from "vitest";
import {
  SOOBSHCHENIE_NOMER,
  VKHOD_FORMA,
  nomerVernyj,
  sostoyanieForma,
  tolkoCifry,
  vseStroki,
  type VhodVkhodForma,
} from "./fixtures/lk/vhod/forma";

// Z3140 (план Астры, №835): данные состояния «Форма: телефон» экрана «Вход в Админ» (макет vhod, md5 52e1006b…).
// Эталоны надписей — отдельные копии строк из maket-vse/sverka-en-dannye/izvlecheno.json (vhod → forma, forma-oshibka, forma-zagruzka), порядок тот же.
const SHAPKA = ["R", "RemLab Админ", "Вход в «Админ»", "Пришлём код в Телеграм", "Телефон"];
const HVOST = [
  "Войти постоянным кодом",
  "Вход для партнёров",
  "Нет доступа? Попросите подключить ваш телефон.",
  "Макет · данные условные",
  "Номер телефона администратора. Код придёт в Телеграм-бота. Пароль не нужен.",
  "Подсказка",
];
const ETALON_FORMA = [...SHAPKA, "Получить код в Телеграме", ...HVOST];
const ETALON_OSHIBKA = [...SHAPKA, "Проверьте номер: он должен быть вида +7 900 123-45-67.", "Получить код в Телеграме", ...HVOST];
const ETALON_ZAGRUZKA = [...SHAPKA, "Отправляем…", ...HVOST];

function vkhod(izm: Partial<VhodVkhodForma>): VhodVkhodForma {
  return { ...VKHOD_FORMA, ...izm };
}

describe("vhod · forma — данные состояния", () => {
  it("по входным данным макета получаются все надписи макета, в том же порядке (12 строк)", () => {
    expect(vseStroki(sostoyanieForma())).toEqual(ETALON_FORMA);
    expect(ETALON_FORMA).toHaveLength(12);
  });

  it("пустое поле, кнопка активна, ошибки нет, на сервер ничего не уходит", () => {
    const s = sostoyanieForma();
    expect(s.etap).toBe("forma");
    expect(s.pole).toEqual({ podpis: "Телефон", znachenie: "", placeholder: "+7 900 123-45-67", tip: "tel", oshibka: false, ariaInvalid: false, soobshchenie: "" });
    expect(s.knopka).toEqual({ podpis: "Получить код в Телеграме", aktivna: true });
    expect(s.otpravitNomer).toBeNull();
    expect(s.ssylki.map((x) => x.podpis)).toEqual(["Войти постоянным кодом", "Вход для партнёров"]);
  });

  it("предсказуемо: тот же вход → тот же результат, вход не меняется (заморожен)", () => {
    const a = sostoyanieForma();
    const b = sostoyanieForma(VKHOD_FORMA);
    expect(b).toEqual(a);
    expect(Object.isFrozen(VKHOD_FORMA)).toBe(true);
    expect(VKHOD_FORMA).toEqual({ telefon: "", nazhali: false });
    expect(JSON.parse(JSON.stringify(a))).toEqual(a);
  });

  it("нажали с неполным номером «+7 900 123-4» — ошибка как в макете: поле красное, сообщение, кнопка прежняя", () => {
    const s = sostoyanieForma(vkhod({ telefon: "+7 900 123-4", nazhali: true }));
    expect(s.etap).toBe("forma-oshibka");
    expect(s.pole).toMatchObject({ znachenie: "+7 900 123-4", oshibka: true, ariaInvalid: true, soobshchenie: SOOBSHCHENIE_NOMER });
    expect(s.knopka).toEqual({ podpis: "Получить код в Телеграме", aktivna: true });
    expect(s.otpravitNomer).toBeNull();
    expect(vseStroki(s)).toEqual(ETALON_OSHIBKA);
    expect(ETALON_OSHIBKA).toHaveLength(13);
  });

  it("нажали с верным номером «+7 900 123-45-67» — «Отправляем…», кнопка серая, уходит +79001234567", () => {
    const s = sostoyanieForma(vkhod({ telefon: "+7 900 123-45-67", nazhali: true }));
    expect(s.etap).toBe("forma-zagruzka");
    expect(s.knopka).toEqual({ podpis: "Отправляем…", aktivna: false });
    expect(s.pole).toMatchObject({ oshibka: false, ariaInvalid: false, soobshchenie: "" });
    expect(s.otpravitNomer).toBe("+79001234567");
    expect(vseStroki(s)).toEqual(ETALON_ZAGRUZKA);
    expect(ETALON_ZAGRUZKA).toHaveLength(12);
  });

  it("пустое поле после нажатия — тоже ошибка; неверный номер без нажатия — ещё не ошибка", () => {
    expect(sostoyanieForma(vkhod({ telefon: "", nazhali: true })).etap).toBe("forma-oshibka");
    const eshche = sostoyanieForma(vkhod({ telefon: "+7 900 123-4", nazhali: false }));
    expect(eshche.etap).toBe("forma");
    expect(eshche.pole.oshibka).toBe(false);
    expect(eshche.pole.znachenie).toBe("+7 900 123-4");
  });

  it("правило номера: +7 и 10 цифр, пробелы, дефисы и скобки не мешают; 8…, без плюса, лишняя цифра, буквы — неверно", () => {
    for (const ok of ["+7 900 123-45-67", "+79001234567", "+7 (900) 123-45-67", " +7-900-123-45-67 "]) expect(nomerVernyj(ok), ok).toBe(true);
    for (const bad of ["", "+7 900 123-4", "8 900 123-45-67", "79001234567", "+7 900 123-45-678", "+7 900 123-45-6a", "+1 900 123-45-67"]) expect(nomerVernyj(bad), bad).toBe(false);
    expect(tolkoCifry("+7 (900) 123-45-67")).toBe("+79001234567");
  });

  it("номер другого вида даёт другой результат: значение поля и номер к отправке считаются из входа", () => {
    const s = sostoyanieForma(vkhod({ telefon: "+7 (912) 000-11-22", nazhali: true }));
    expect(s.pole.znachenie).toBe("+7 (912) 000-11-22");
    expect(s.otpravitNomer).toBe("+79120001122");
  });
});
