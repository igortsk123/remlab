import { describe, expect, it } from "vitest";
import { KOD_PODSKAZKA_INPUT, KOD_TIP, kodPodskazkaView } from "./fixtures/lk/vhod/kod-podskazka";

// Z3148 (план Астры № 847, тип А): состояние «код + открытая подсказка» экрана «Вход в Админ». Ожидаемый вид записан литералами из макета.
describe("вход в Админ · kod-podskazka", () => {
  it("известный вход → вид из макета (подсказка открыта, 42 с до повтора)", () => {
    expect(kodPodskazkaView(KOD_PODSKAZKA_INPUT)).toEqual({
      brand: "RemLab Админ",
      heading: "Код из Телеграма",
      lead: "Отправили на +7 900 123-45-67",
      tip: {
        buttonLabel: "Подсказка",
        expanded: true,
        text: "Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код.",
      },
      openBot: "Открыть бота",
      code: { label: "Код", placeholder: "6 цифр", maxLength: 6 },
      submit: "Войти",
      resend: { kind: "wait", text: "Ещё раз — через 42 с" },
      links: ["Изменить номер", "Войти постоянным кодом"],
      demoNote: "Макет · данные условные",
      textCount: 15,
    });
  });

  it("текст подсказки не подменён: ровно фраза макета", () => {
    expect(KOD_TIP).toBe("Код действует 10 минут и сработает один раз. Не пришёл? Откройте бота: код уже в чате. Подойдёт и постоянный код.");
  });

  it("подсказка закрыта → текста нет, развёрнуто false, текстов 14 (как в состоянии kod)", () => {
    const v = kodPodskazkaView({ ...KOD_PODSKAZKA_INPUT, tipOpen: false });
    expect(v.tip).toEqual({ buttonLabel: "Подсказка", expanded: false, text: null });
    expect(v.textCount).toBe(14);
  });

  it("счётчик секунд берётся из входа: 1 с и 59 с", () => {
    expect(kodPodskazkaView({ ...KOD_PODSKAZKA_INPUT, secondsLeft: 1 }).resend).toEqual({ kind: "wait", text: "Ещё раз — через 1 с" });
    expect(kodPodskazkaView({ ...KOD_PODSKAZKA_INPUT, secondsLeft: 59 }).resend.text).toBe("Ещё раз — через 59 с");
  });

  it("0 секунд → вместо статуса кнопка «Отправить код ещё раз»", () => {
    expect(kodPodskazkaView({ ...KOD_PODSKAZKA_INPUT, secondsLeft: 0 }).resend).toEqual({ kind: "button", text: "Отправить код ещё раз" });
  });

  it("телефон из входа попадает в подпись, а не зашит", () => {
    expect(kodPodskazkaView({ ...KOD_PODSKAZKA_INPUT, phone: "+7 901 000-00-00" }).lead).toBe("Отправили на +7 901 000-00-00");
  });

  it("плохой вход → ошибка, а не молчаливая подстановка", () => {
    for (const phone of ["", "+7 900 123-4", "89001234567", "+7 900 123-45-67 "]) {
      expect(() => kodPodskazkaView({ ...KOD_PODSKAZKA_INPUT, phone })).toThrow(RangeError);
    }
    for (const secondsLeft of [-1, 1.5, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(() => kodPodskazkaView({ ...KOD_PODSKAZKA_INPUT, secondsLeft })).toThrow(RangeError);
    }
  });

  it("результат предсказуем: два вызова дают равный вид, вход не меняется", () => {
    const input = { ...KOD_PODSKAZKA_INPUT };
    expect(kodPodskazkaView(input)).toEqual(kodPodskazkaView(input));
    expect(input).toEqual({ phone: "+7 900 123-45-67", secondsLeft: 42, tipOpen: true });
  });
});
