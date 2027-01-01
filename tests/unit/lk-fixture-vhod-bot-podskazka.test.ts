// Z3156 (план Астры №859, тип А): состояние «bot-podskazka» входа в Админ собирается из известного входа, результат предсказуем.
import { describe, expect, it } from "vitest";

import {
  BOT_PODSKAZKA_INPUT,
  BOT_STEP_TEXTS,
  botPodskazkaView,
  botStepView,
} from "./fixtures/lk/vhod/bot-podskazka";

// Тексты состояний — ПРЯМАЯ копия `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ vhod, состояния bot и bot-podskazka): все записи по порядку, в том числе «R», data-tip и «Подсказка».
const IZVLECHENO_BOT = ["R", "RemLab Админ", "Подключите бота", "Один раз, чтобы получать коды", "Откройте в Телеграме бота «RemLab ЛК».", "Нажмите «Запустить».", "Нажмите «Поделиться номером».", "Открыть бота", "Готово — получить код", "Изменить номер", "Войти постоянным кодом", "Макет · данные условные", "Номер в боте должен совпадать с тем, который вы дали нам.", "Подсказка"]; // 14
const IZVLECHENO_BOT_PODSKAZKA = [...IZVLECHENO_BOT.slice(0, 12), "Номер в боте должен совпадать с тем, который вы дали нам.", ...IZVLECHENO_BOT.slice(12)]; // 15: перед data-tip ещё раскрытая подсказка (qpop)

describe("вход в Админ: состояние bot-podskazka", () => {
  it("счёт текстов — как в izvlecheno.json: 15 у bot-podskazka, 14 у bot; список совпадает с макетом строка в строку", () => {
    const open = botStepView({ botName: "RemLab ЛК", hintOpen: true });
    const closed = botStepView({ botName: "RemLab ЛК", hintOpen: false });
    expect(open.texts).toEqual(IZVLECHENO_BOT_PODSKAZKA);
    expect(closed.texts).toEqual(IZVLECHENO_BOT);
    expect(open.counts.texts).toBe(15);
    expect(closed.counts.texts).toBe(14);
    // число — длина списка, а не отдельная цифра: меняется список — меняется счёт
    for (const v of [open, closed]) expect(v.counts.texts).toBe(v.texts.length);
    // «Подсказка» (aria-label) и data-tip считаются и у закрытой подсказки
    expect(closed.texts.slice(-2)).toEqual([BOT_STEP_TEXTS.hint, BOT_STEP_TEXTS.hintButtonLabel]);
    expect(closed.texts[0]).toBe("R");
  });

  it("из известного входа получается ровно этот вид (слова макета, порядок, подсказка раскрыта)", () => {
    expect(botStepView({ botName: "RemLab ЛК", hintOpen: true })).toEqual({
      state: "bot-podskazka",
      step: "bot",
      brand: "RemLab Админ",
      heading: "Подключите бота",
      lead: "Один раз, чтобы получать коды",
      steps: [
        { n: 1, text: "Откройте в Телеграме бота «RemLab ЛК»." },
        { n: 2, text: "Нажмите «Запустить»." },
        { n: 3, text: "Нажмите «Поделиться номером»." },
      ],
      buttons: [
        { kind: "secondary", label: "Открыть бота", disabled: false },
        { kind: "primary", label: "Готово — получить код", disabled: false },
      ],
      links: [
        { kind: "change-phone", label: "Изменить номер" },
        { kind: "permanent-code", label: "Войти постоянным кодом" },
      ],
      hint: { open: true, text: "Номер в боте должен совпадать с тем, который вы дали нам.", buttonLabel: "Подсказка" },
      demoNote: "Макет · данные условные",
      texts: IZVLECHENO_BOT_PODSKAZKA,
      counts: { steps: 3, buttons: 2, links: 2, texts: 15 },
    });
    expect(botPodskazkaView()).toEqual(botStepView(BOT_PODSKAZKA_INPUT));
  });

  it("воспроизводимо: тот же вход — тот же вид; вход не меняется; два вызова не делят общие массивы", () => {
    const input = { botName: "RemLab ЛК", hintOpen: true };
    const before = JSON.stringify(input);
    const a = botStepView(input);
    const b = botStepView(input);
    expect(a).toEqual(b);
    expect(JSON.stringify(input)).toBe(before);
    a.steps.push({ n: 4, text: "лишний" });
    a.links.length = 0;
    expect(botStepView(input).steps).toHaveLength(3);
    expect(botStepView(input).links).toHaveLength(2);
  });

  it("подсказка раскрыта — текст есть и считается; закрыта (состояние bot) — текста нет, остальное то же", () => {
    const open = botStepView({ botName: "RemLab ЛК", hintOpen: true });
    const closed = botStepView({ botName: "RemLab ЛК", hintOpen: false });
    expect(closed.state).toBe("bot");
    expect(closed.hint).toEqual({ open: false, text: null, buttonLabel: "Подсказка" });
    expect(closed.counts.texts).toBe(open.counts.texts - 1);
    expect({ ...closed, state: open.state, hint: open.hint, counts: open.counts, texts: open.texts }).toEqual(open);
    // подсказка — про номер: слова те же, что в форме (`LoginForm.tsx`, шаг bot): номер в боте должен совпадать с данным нам
    expect(BOT_STEP_TEXTS.hint).toContain("Номер в боте должен совпадать");
  });

  it("занято (отправка идёт) — закрыта только кнопка «Готово», остальное не меняется", () => {
    const busy = botStepView({ ...BOT_PODSKAZKA_INPUT, busy: true });
    expect(busy.buttons.map((b) => b.disabled)).toEqual([false, true]);
    expect(busy.buttons[1]?.label).toBe(BOT_STEP_TEXTS.submit);
    expect({ ...busy, buttons: botPodskazkaView().buttons }).toEqual(botPodskazkaView());
    expect(botStepView({ ...BOT_PODSKAZKA_INPUT, busy: false }).buttons[1]?.disabled).toBe(false);
  });

  it("имя бота входит только в первый шаг, пробелы по краям срезаются; пустое имя — ошибка, а не пустая подпись", () => {
    const v = botStepView({ botName: "  Другой бот  ", hintOpen: true });
    expect(v.steps[0]?.text).toBe("Откройте в Телеграме бота «Другой бот».");
    expect(v.steps.slice(1)).toEqual(botPodskazkaView().steps.slice(1));
    for (const bad of ["", "   ", "\n\t"]) {
      expect(() => botStepView({ botName: bad, hintOpen: true }), JSON.stringify(bad)).toThrow("botName");
    }
  });

  it("на экране нет ни адресов, ни ключей, ни настоящих людей: только слова макета и имя бота", () => {
    const all = JSON.stringify(botPodskazkaView());
    expect(all).not.toMatch(/https?:|@|\+\d|\d{6,}|token|secret/i);
    // каждое слово из словаря попало на экран: ничего не потеряно, ничего лишнего не выдумано
    for (const [key, text] of Object.entries(BOT_STEP_TEXTS)) expect(all, key).toContain(text);
  });
});
