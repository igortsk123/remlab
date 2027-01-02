import { describe, expect, it } from "vitest";
import { loginScreenSource, loginStepSource } from "./_lk-login-source";
import {
  MAKET_POSTOYANNYJ_PODSKAZKA, PODSKAZKA_CASES, PODSKAZKA_TEXT, RASKHOZHDENIYA, ZAGOLOVOK_MAKETA, podskazkaView, type PodskazkaInput,
} from "./fixtures/lk/vhod/postoyannyj-podskazka";

// Z3160 (план Астры №865, тип А): данные состояния «Вход постоянным кодом, подсказка» входа в Админ — чистая функция «входные → ожидаемый вид» + сверка с настоящим экраном и макетом.
// Без базы, сети и времени. Тест должен отличать правильное от неправильного: поломка текста, порядка, счётчиков, признака ошибки поля или расхождение с экраном — красный.

// Z4044 (№37): форма входа собрана из общих шагов — «файл экрана» = форма + шаги + модель слов (см. `_lk-login-source.ts`); шаг «perm» — `PermanentStep.tsx`.
const screenSource = loginScreenSource();
const permBlock = (): string => {
  const src = loginStepSource("perm");
  return src.slice(src.indexOf("<form"));
};

describe("podskazkaView: ожидаемый вид по входным", () => {
  it("обычное состояние (админ): надпись, заголовок, подпись, два поля, «Войти» и «Получить код в Телеграме», нижняя строка, плашек нет", () => {
    expect(podskazkaView(PODSKAZKA_CASES.obychnoe)).toEqual({
      brand: "RemLab Админ",
      title: "Вход постоянным кодом",
      lead: "Телефон и постоянный код из 6 цифр, который вам выдали. Бот не нужен.",
      hint: "Бот не нужен.",
      notice: null,
      fields: [
        { label: "Телефон", type: "tel", placeholder: "+7 900 123-45-67", maxLength: null, invalid: false },
        { label: "Постоянный код", type: "password", placeholder: "6 цифр", maxLength: 6, invalid: false },
      ],
      buttons: [
        { label: "Войти", kind: "submit", disabled: false },
        { label: "Получить код в Телеграме", kind: "text", disabled: false },
      ],
      footer: { text: "Нет доступа? Попросите, чтобы вам подключили телефон.", mailto: null },
      alerts: [],
      counters: { fields: 2, buttons: 2, alerts: 0, invalidFields: 0, links: 0 },
    });
  });

  it("подсказка — последнее предложение подписи: «Бот не нужен.»", () => {
    const v = podskazkaView(PODSKAZKA_CASES.obychnoe);
    expect(v.lead.endsWith(v.hint)).toBe(true);
    expect(v.hint).toBe("Бот не нужен.");
  });

  it("код — поле скрытого ввода на 6 знаков, телефон — обычное поле телефона без ограничения длины", () => {
    const [phone, code] = podskazkaView(PODSKAZKA_CASES.obychnoe).fields;
    expect(phone).toMatchObject({ type: "tel", maxLength: null });
    expect(code).toMatchObject({ type: "password", maxLength: 6 });
  });

  it("бот отключён: сверху плашка-пояснение, ссылки «Получить код в Телеграме» нет, «Войти» одна", () => {
    const v = podskazkaView(PODSKAZKA_CASES.botOtkljuchen);
    expect(v.notice).toBe("Код из Телеграма пока не подключён — войдите постоянным кодом.");
    expect(v.buttons.map((b) => b.label)).toEqual(["Войти"]);
    expect(v.counters.buttons).toBe(1);
  });

  it("ошибка входа: одна плашка, ОБА поля помечены ошибочными, «Войти» активна", () => {
    const v = podskazkaView(PODSKAZKA_CASES.nevernyj);
    expect(v.alerts).toEqual(["Неверный телефон или код. Проверьте и попробуйте ещё раз."]);
    expect(v.fields.map((f) => f.invalid)).toEqual([true, true]);
    expect(v.counters).toMatchObject({ alerts: 1, invalidFields: 2 });
    expect(v.buttons[0]).toMatchObject({ label: "Войти", disabled: false });
  });

  it.each([
    ["emptyPhone", "Введите номер телефона."],
    ["badPhone", "Проверьте номер: он должен быть вида +7 900 123-45-67."],
    ["emptyCode", "Введите 6 цифр кода."],
    ["badCode", "Код — это 6 цифр."],
    ["wrong", "Неверный телефон или код. Проверьте и попробуйте ещё раз."],
    ["server", "Не получилось. Попробуйте ещё раз."],
  ] as const)("ошибка %s → «%s»", (error, text) => {
    expect(podskazkaView({ admin: true, error }).alerts).toEqual([text]);
  });

  it("закрытый вход: плашка со временем, «Войти» неактивна, ссылка на Телеграм активна; с ошибкой — две плашки, ошибка выше", () => {
    const v = podskazkaView(PODSKAZKA_CASES.zakryt);
    expect(v.alerts).toEqual(["Слишком много попыток. Вход откроется в 14:05."]);
    expect(v.buttons.map((b) => [b.label, b.disabled])).toEqual([["Войти", true], ["Получить код в Телеграме", false]]);
    expect(v.counters.invalidFields).toBe(0);
    const both = podskazkaView({ ...PODSKAZKA_CASES.zakryt, error: "wrong" });
    expect(both.alerts).toEqual(["Неверный телефон или код. Проверьте и попробуйте ещё раз.", "Слишком много попыток. Вход откроется в 14:05."]);
  });

  it("есть почта: нижняя строка «Нет доступа? Написать нам» со ссылкой mailto и темой; надпись партнёра «RemLab ЛК»", () => {
    const v = podskazkaView(PODSKAZKA_CASES.sPochtoj);
    expect(v.brand).toBe("RemLab ЛК");
    expect(v.footer.text).toBe("Нет доступа? Написать нам");
    expect(v.footer.mailto).toBe("mailto:pomosh@example.com?subject=%D0%94%D0%BE%D1%81%D1%82%D1%83%D0%BF%20%D0%BA%20%D0%BA%D0%B0%D0%B1%D0%B8%D0%BD%D0%B5%D1%82%D1%83%20RemLab");
    expect(v.counters.links).toBe(1);
  });

  it("админ и партнёр без почты отличаются только надписью над формой", () => {
    const a = podskazkaView({ admin: true });
    const p = podskazkaView({ admin: false });
    expect({ ...a, brand: "" }).toEqual({ ...p, brand: "" });
    expect([a.brand, p.brand]).toEqual(["RemLab Админ", "RemLab ЛК"]);
  });

  it("предсказуемо: повтор даёт то же, входные не меняются, результаты независимы", () => {
    for (const input of Object.values(PODSKAZKA_CASES) as PodskazkaInput[]) {
      const frozen = Object.freeze({ ...input });
      const before = JSON.stringify(frozen);
      const one = podskazkaView(frozen);
      expect(JSON.stringify(podskazkaView(frozen))).toBe(JSON.stringify(one));
      expect(JSON.stringify(frozen)).toBe(before);
      one.fields.length = 0;
      one.buttons.push({ label: "лишнее", kind: "text", disabled: false });
      expect(podskazkaView(frozen).fields).toHaveLength(2);
      expect(podskazkaView(frozen).buttons.map((b) => b.label)).not.toContain("лишнее");
    }
  });

  it("негодные входные — отказ с причиной: почта не вида имя@домен, время не «ЧЧ:ММ»", () => {
    expect(() => podskazkaView({ admin: true, contact: "не-почта" })).toThrow(/почта/);
    expect(() => podskazkaView({ admin: true, contact: "a@b" })).toThrow(/почта/);
    expect(() => podskazkaView({ admin: true, blockedAt: "24:00" })).toThrow(/ЧЧ:ММ/);
    expect(() => podskazkaView({ admin: true, blockedAt: "9:05" })).toThrow(/ЧЧ:ММ/);
  });
});

describe("сверка с настоящим экраном (components/lk/LoginForm.tsx, шаг perm)", () => {
  it.each(Object.entries(PODSKAZKA_TEXT))("текст «%s» стоит в файле экрана", (_k, text) => {
    expect(screenSource, `нет в LoginForm.tsx: ${text}`).toContain(text);
  });

  it("порядок на экране: заголовок, плашка, телефон, код, ошибка, закрытый вход, «Войти», «Получить код в Телеграме», нижняя строка", () => {
    const block = permBlock();
    expect(block.length).toBeGreaterThan(200);
    // ошибка поля стоит у самого поля (`error={…}` в Input), отдельной строки ошибки в шаге нет
    const marks = ["{PERM_STEP_TEXT.title}", "{p.botOff &&", "label={PERM_STEP_TEXT.phone}", "label={PERM_STEP_TEXT.code}", "{m.blocked &&", "{PERM_STEP_TEXT.submit}</Button>", "{m.showGetTg &&", "{PERM_STEP_TEXT.noAccess}"];
    const pos = marks.map((m) => block.indexOf(m));
    expect(pos.every((p) => p >= 0), `не нашла на экране: ${marks.filter((_m, i) => pos[i]! < 0).join(" | ")}`).toBe(true);
    expect([...pos].sort((x, y) => x - y)).toEqual(pos);
  });

  it("поле кода — скрытый ввод на 6 знаков, «6 цифр» в подсказке поля; ссылка на Телеграм прячется при отключённом боте", () => {
    const perm = loginStepSource("perm");
    expect(perm).toContain('type="password"');
    expect(perm).toContain("export const PERM_CODE_LENGTH = 6;");
    expect(perm).toContain("maxLength={PERM_CODE_LENGTH}");
    expect(perm).toContain('codePlaceholder: "6 цифр"');
    expect(perm).toContain("showGetTg: !botOff");
    expect(perm).toContain("{m.showGetTg && (");
    expect(perm).toContain("error={m.codeError === null ? undefined : <span role=\"alert\">{m.codeError}</span>}");
  });
});

describe("сверка с макетом (maket-vse … izvlecheno.json, vhod: postoyannyj-podskazka)", () => {
  const screenTexts = (): string[] => {
    const v = podskazkaView({ admin: true });
    return [v.brand, v.title, v.lead, ...v.fields.flatMap((f) => [f.label, f.placeholder]), ...v.buttons.map((b) => b.label), v.footer.text];
  };

  it("каждая строка макета есть на экране дословно или названа в расхождениях; лишних расхождений нет", () => {
    const onScreen = new Set(screenTexts());
    const listed = new Set(RASKHOZHDENIYA.map((r) => r.maket));
    for (const t of MAKET_POSTOYANNYJ_PODSKAZKA) expect(onScreen.has(t) || listed.has(t), `строка макета без пары: «${t}»`).toBe(true);
    for (const r of RASKHOZHDENIYA) {
      expect(MAKET_POSTOYANNYJ_PODSKAZKA.includes(r.maket), `расхождение про строку, которой нет в макете: «${r.maket}»`).toBe(true);
      expect(onScreen.has(r.maket), `«${r.maket}» совпадает с экраном — это не расхождение`).toBe(false);
    }
  });

  it("расхождений ровно 5: 2 переформулированных и 3 строки макета, которых на экране нет (значок «?», всплывашка, пометка макета)", () => {
    expect(RASKHOZHDENIYA).toHaveLength(5);
    expect(RASKHOZHDENIYA.filter((r) => r.ekran !== null)).toHaveLength(2);
    for (const r of RASKHOZHDENIYA.filter((x) => x.ekran !== null)) expect(screenTexts().includes(r.ekran!), `нет на экране: «${r.ekran}»`).toBe(true);
    for (const r of RASKHOZHDENIYA.filter((x) => x.ekran === null && x.maket === "Макет · данные условные")) expect(screenSource.includes(r.maket)).toBe(false);
    expect(screenSource).not.toContain('aria-label="Подсказка"');
  });

  it("заголовок макета «Постоянный код» ≠ заголовок экрана «Вход постоянным кодом» (строка совпадает лишь с подписью поля)", () => {
    const v = podskazkaView({ admin: true });
    expect(v.title).not.toBe(ZAGOLOVOK_MAKETA);
    expect(v.fields[1]!.label).toBe(ZAGOLOVOK_MAKETA);
  });

  it("подсказка макета «Постоянный код из 6 цифр вам выдали. Бот не нужен.» на экране — подпись под заголовком, которая заканчивается теми же словами", () => {
    const maketHint = "Постоянный код из 6 цифр вам выдали. Бот не нужен.";
    const v = podskazkaView({ admin: true });
    expect(maketHint.endsWith(v.hint)).toBe(true);
    expect(v.lead.endsWith(v.hint)).toBe(true);
    expect(v.lead).not.toBe(maketHint);
  });
});
