import { readFileSync } from "node:fs";
import React, { createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { PermStepProps } from "@/components/lk/login/PermanentStep";
import { LOGIN_ERRORS, initialLoginState, loginView, reduceLogin, type LoginErrorKey, type LoginEvent, type LoginState, type LoginStep } from "@/lib/lk/login-state";
import { formatPhone, normalizePhone } from "@/lib/lk/phone";

// Z4042 · план Астры №035: шаг «Вход постоянным кодом» — переключение способов входа не отправляет лишних запросов; тест отличает правильное от неправильного.
// Файл назван `.test.ts`, а не `.test.tsx`, как у Z3854 (034): vitest берёт только `tests/unit/**/*.test.ts`; разметка строится через `createElement`.
// Запрос «в пути» для шага — это `onSubmit` (проверка кода); запроса кода в Телеграм у этого шага нет вообще, поэтому любое лишнее нажатие считаем по вызовам `onSubmit`.

// tsconfig держит `jsx: preserve` (Next), а vitest собирает tsx «классически»: компоненту нужен глобальный React — так же делает lk-code-step.test.ts.
(globalThis as { React?: unknown }).React = React;
const { PERM_CODE_LENGTH, PERM_STEP_TEXT, PermanentStep, permCodeInput, permProblem, permStepModel } = await import("@/components/lk/login/PermanentStep");

const T0 = 1_800_000_000_000; // «сейчас» — фиксированная метка, не часы машины
const GOOD_PHONE = "+7 900 123-45-67";
const FORM = readFileSync(new URL("../../components/lk/LoginForm.tsx", import.meta.url), "utf8");

const run = (events: LoginEvent[], from: LoginState = initialLoginState): LoginState => events.reduce(reduceLogin, from);
/** Шаг постоянного кода, открытый ходом «go». */
const permState = (): LoginState => run([{ type: "go", step: "perm" }]);
const closed = (): LoginState => run([{ type: "failed", status: 429, now: T0, retryAfterSec: 120, during: "check", way: "perm" }], permState());
const inFlight = (): LoginState => run([{ type: "submit-code", code: "123456", now: T0 }], permState());
const withError = (key: LoginErrorKey): LoginState => ({ ...permState(), error: key });

type Calls = { submit: [string, string][]; invalid: LoginErrorKey[]; phone: string[]; code: string[]; getTg: number };
const mk = (over: Partial<PermStepProps> = {}): { p: PermStepProps; calls: Calls } => {
  const calls: Calls = { submit: [], invalid: [], phone: [], code: [], getTg: 0 };
  const p: PermStepProps = {
    state: permState(), now: T0, botOff: false, phoneText: GOOD_PHONE, onPhoneChange: (t) => void calls.phone.push(t), code: "",
    onCodeChange: (d) => void calls.code.push(d), onSubmit: (ph, c) => void calls.submit.push([ph, c]), onInvalid: (k) => void calls.invalid.push(k),
    onGetTg: () => void (calls.getTg += 1), contact: null, blockedAt: "14:35", ...over,
  };
  return { p, calls };
};
const html = (over: Partial<PermStepProps> = {}): string => renderToStaticMarkup(createElement(PermanentStep, mk(over).p));

/** Открытая тег-строка кнопки по её подписи (без класса) — видно `disabled`, `data-loading`. */
const buttonTag = (markup: string, label: string): string => {
  for (const part of markup.split("<button").slice(1)) {
    const inner = part.slice(0, part.indexOf("</button>"));
    if (inner.slice(inner.indexOf(">") + 1).replace(/<[^>]*>/g, "") === label) return inner.slice(0, inner.indexOf(">") + 1).replace(/ class="[^"]*"/, "");
  }
  return "";
};

// Дерево элементов шага без отрисовки: у шага нет хуков, поэтому его можно вызвать как функцию и достать обработчики (`onSubmit`, `onPress`, `onChange`, `onBlur`) из пропсов.
type El = ReactElement<{ children?: ReactNode } & Record<string, unknown>>;
const elements = (n: ReactNode, out: El[] = []): El[] => {
  if (Array.isArray(n)) n.forEach((c) => elements(c, out));
  else if (isValidElement(n)) {
    out.push(n as El);
    elements((n as El).props.children, out);
  }
  return out;
};
const textOf = (n: ReactNode): string => (Array.isArray(n) ? n.map(textOf).join("") : typeof n === "string" || typeof n === "number" ? String(n) : isValidElement(n) ? textOf((n as El).props.children) : "");
const tree = (over: Partial<PermStepProps> = {}): { els: El[]; calls: Calls } => {
  const { p, calls } = mk(over);
  return { els: elements(PermanentStep(p)), calls };
};
const fire = (fn: unknown, ...args: unknown[]): void => (fn as (...a: unknown[]) => void)(...args);
const button = (els: El[], label: string): El | undefined => els.find((e) => typeof e.type !== "string" && textOf(e.props.children) === label);
const press = (els: El[], label: string): void => {
  const b = button(els, label);
  expect(b, `кнопка «${label}» есть`).toBeDefined();
  fire(b!.props.onPress);
};
const field = (els: El[], label: string): El => {
  const f = els.find((e) => e.props.label === label);
  expect(f, `поле «${label}» есть`).toBeDefined();
  return f!;
};
/** Отправить форму (Enter или «Войти»); сообщает, был ли `preventDefault`. */
const submitForm = (els: El[]): boolean => {
  let prevented = false;
  fire(els.find((e) => e.type === "form")!.props.onSubmit, { preventDefault: () => { prevented = true; } });
  return prevented;
};
const typeCode = (els: El[], raw: string): void => fire(field(els, PERM_STEP_TEXT.code).props.onChange, raw);
const nothingSent = (c: Calls): void => {
  expect(c.submit, "запрос не ушёл").toEqual([]);
  expect(c.invalid, "ошибка поля не выдана").toEqual([]);
};

describe("переключение способов входа не отправляет запросов", () => {
  it("«Получить код в Телеграме» только переключает: один вызов onGetTg, ни проверки кода, ни правки полей", () => {
    const { els, calls } = tree({ phoneText: GOOD_PHONE, code: "123456" });
    press(els, PERM_STEP_TEXT.getTg);
    expect(calls.getTg).toBe(1);
    nothingSent(calls);
    expect(calls.phone).toEqual([]);
    expect(calls.code).toEqual([]);
  });

  it("переход между шагами в форме — только смена шага: запрос в пути не появляется, ошибка сбрасывается, телефон и вход остаются как были", () => {
    for (const from of ["phone", "code", "bot"] as LoginStep[]) {
      const s = run([{ type: "go", step: from }, { type: "go", step: "perm" }]);
      expect(s, `${from} → perm`).toMatchObject({ step: "perm", waiting: false, error: null, blockedUntil: null });
      const back = run([{ type: "go", step: "phone" }], s);
      expect(back, "perm → phone").toMatchObject({ step: "phone", waiting: false, error: null });
    }
    const wrong = run([{ type: "failed", status: 401, now: T0, way: "perm", during: "check" }], permState());
    expect(wrong.error).toBe("wrong");
    expect(run([{ type: "go", step: "phone" }], wrong)).toMatchObject({ waiting: false, error: null });
    // закрытый вход переключение не открывает и не закрывает
    expect(run([{ type: "go", step: "phone" }], closed()).blockedUntil).toBe(T0 + 120_000);
  });

  it("при закрытом входе и при запросе в пути переключиться можно — это по-прежнему без запроса", () => {
    for (const st of [closed(), inFlight()]) {
      const { els, calls } = tree({ state: st });
      press(els, PERM_STEP_TEXT.getTg);
      expect(calls.getTg).toBe(1);
      nothingSent(calls);
    }
    expect(html({ state: closed() })).toContain(PERM_STEP_TEXT.getTg);
  });

  it("бота нет: «Получить код в Телеграме» не показывается (переключаться некуда) и сверху пояснение; бот есть — наоборот", () => {
    const off = html({ botOff: true });
    expect(off).not.toContain(PERM_STEP_TEXT.getTg);
    expect(off).toContain(PERM_STEP_TEXT.botOff);
    const on = html({ botOff: false });
    expect(on).toContain(PERM_STEP_TEXT.getTg);
    expect(on).not.toContain(PERM_STEP_TEXT.botOff);
    expect(permStepModel(permState(), T0, true).showGetTg).toBe(false);
    expect(permStepModel(permState(), T0, false).showGetTg).toBe(true);
  });
});

describe("отправка: только верный ввод, вход открыт, запроса в пути нет", () => {
  it("правила ввода: телефон и шесть цифр; первая проблема — ключ ошибки", () => {
    expect(permProblem("", "123456")).toBe("emptyPhone");
    expect(permProblem("   ", "123456")).toBe("emptyPhone");
    expect(permProblem("123", "123456")).toBe("badPhone");
    expect(permProblem(GOOD_PHONE, "")).toBe("emptyCode");
    expect(permProblem(GOOD_PHONE, "   ")).toBe("emptyCode");
    expect(permProblem(GOOD_PHONE, "12345")).toBe("badCode");
    expect(permProblem(GOOD_PHONE, "1234567")).toBe("badCode");
    expect(permProblem(GOOD_PHONE, "12a456")).toBe("badCode");
    expect(permProblem(GOOD_PHONE, "123456")).toBeNull();
    expect(permProblem(GOOD_PHONE, " 123456 ")).toBeNull();
    expect(PERM_CODE_LENGTH).toBe(6);
  });

  it("те же правила, что у состояния формы: ошибка шага = ошибка, которую выдал бы reduceLogin", () => {
    expect(run([{ type: "submit-phone", phoneText: "", now: T0 }]).error).toBe(permProblem("", "123456"));
    expect(run([{ type: "submit-phone", phoneText: "123", now: T0 }]).error).toBe(permProblem("123", "123456"));
    for (const c of ["", "12345", "12a456"]) expect(run([{ type: "submit-code", code: c, now: T0 }]).error).toBe(permProblem(GOOD_PHONE, c));
  });

  it("Enter / «Войти» с верным вводом — ровно один onSubmit с телефоном и кодом без пробелов; preventDefault есть", () => {
    const { els, calls } = tree({ code: " 123456 " });
    expect(submitForm(els)).toBe(true);
    expect(calls.submit).toEqual([[GOOD_PHONE, "123456"]]);
    expect(calls.invalid).toEqual([]);
  });

  it("неверный ввод — запроса нет, выдаётся ключ ошибки поля", () => {
    const cases: [Partial<PermStepProps>, LoginErrorKey][] = [
      [{ phoneText: "", code: "123456" }, "emptyPhone"],
      [{ phoneText: "12", code: "123456" }, "badPhone"],
      [{ code: "" }, "emptyCode"],
      [{ code: "12345" }, "badCode"],
    ];
    for (const [over, key] of cases) {
      const { els, calls } = tree(over);
      submitForm(els);
      expect(calls.submit, key).toEqual([]);
      expect(calls.invalid, key).toEqual([key]);
    }
  });

  it("вход закрыт или запрос уже в пути: ни запроса, ни ошибки, форма всё равно не отправляется браузером", () => {
    for (const st of [closed(), inFlight()]) {
      const { els, calls } = tree({ state: st, code: "123456" });
      expect(submitForm(els)).toBe(true);
      nothingSent(calls);
    }
  });

  it("кнопка «Войти»: при закрытом входе неактивна, при запросе крутится и не закрыта, в обычном виде активна", () => {
    expect(buttonTag(html({ state: closed() }), PERM_STEP_TEXT.submit)).toContain("disabled");
    expect(buttonTag(html({ state: closed() }), PERM_STEP_TEXT.submit)).not.toContain("data-loading");
    expect(buttonTag(html({ state: inFlight() }), PERM_STEP_TEXT.submit)).toContain("data-loading");
    expect(buttonTag(html({ state: permState() }), PERM_STEP_TEXT.submit)).not.toMatch(/disabled|data-loading/);
    const m = permStepModel(closed(), T0, false);
    expect(m).toMatchObject({ blocked: true, submitDisabled: true, submitLoading: false });
    expect(permStepModel(inFlight(), T0, false)).toMatchObject({ busy: true, submitLoading: true, submitDisabled: false });
  });
});

describe("поле кода: шесть цифр уходят сами, но только когда это не лишний запрос", () => {
  it("лишнее отбрасывается: только цифры, не больше шести", () => {
    const m = { busy: false, blocked: false };
    expect(permCodeInput("12-34 56", GOOD_PHONE, m).digits).toBe("123456");
    expect(permCodeInput("1234567890", GOOD_PHONE, m).digits).toBe("123456");
    expect(permCodeInput("abc", GOOD_PHONE, m).digits).toBe("");
  });

  it("пять цифр не отправляются; шесть при верном телефоне — один onSubmit", () => {
    const a = tree();
    typeCode(a.els, "12345");
    expect(a.calls.code).toEqual(["12345"]);
    nothingSent(a.calls);
    const b = tree();
    typeCode(b.els, "123456");
    expect(b.calls.code).toEqual(["123456"]);
    expect(b.calls.submit).toEqual([[GOOD_PHONE, "123456"]]);
  });

  it("шесть цифр при пустом или неверном телефоне сами не отправляются и ошибок не выдают (телефон ещё вводят)", () => {
    for (const phoneText of ["", "12", "+7 900"]) {
      const { els, calls } = tree({ phoneText });
      typeCode(els, "123456");
      expect(calls.code).toEqual(["123456"]);
      nothingSent(calls);
    }
    expect(normalizePhone("+7 900")).toBeNull();
  });

  it("шесть цифр при закрытом входе или запросе в пути — без отправки", () => {
    for (const st of [closed(), inFlight()]) {
      const { els, calls } = tree({ state: st });
      typeCode(els, "123456");
      expect(calls.code).toEqual(["123456"]);
      nothingSent(calls);
    }
  });
});

describe("ошибки, закрытый вход, поля", () => {
  it("ошибки телефона — под полем телефона, остальные — под полем кода", () => {
    for (const k of ["emptyPhone", "badPhone"] as LoginErrorKey[]) {
      expect(permStepModel(withError(k), T0, false), k).toMatchObject({ phoneError: LOGIN_ERRORS[k], codeError: null });
    }
    for (const k of ["emptyCode", "badCode", "wrong", "wrongTg", "server"] as LoginErrorKey[]) {
      expect(permStepModel(withError(k), T0, false), k).toMatchObject({ phoneError: null, codeError: LOGIN_ERRORS[k] });
    }
    expect(permStepModel(permState(), T0, false)).toMatchObject({ phoneError: null, codeError: null });
  });

  it("текст ошибки виден в разметке один раз, без ошибки — текстов ошибок нет", () => {
    const bad = html({ state: withError("wrong") });
    expect(bad.split(LOGIN_ERRORS.wrong).length - 1).toBe(1);
    const clean = html({ state: permState() });
    for (const t of Object.values(LOGIN_ERRORS)) expect(clean).not.toContain(t);
  });

  it("закрытый вход — плашка со временем, не ошибка поля; без закрытия плашки нет", () => {
    const m = permStepModel(closed(), T0, false);
    expect(loginView(closed(), T0).view).toBe("blocked");
    expect([m.phoneError, m.codeError]).toEqual([null, null]);
    expect(html({ state: closed() })).toContain(PERM_STEP_TEXT.blocked("14:35"));
    expect(html({ state: permState() })).not.toContain("Слишком много попыток");
    // вход откроется: по истечении срока плашка снимается
    expect(permStepModel(closed(), T0 + 120_001, false).blocked).toBe(false);
  });

  it("поля: телефон — tel, постоянный код — скрытый ввод из шести цифр с цифровой клавиатурой", () => {
    const h = html();
    const code = /<input[^>]*type="password"[^>]*>/i.exec(h)?.[0] ?? "";
    expect(code).toMatch(/autocomplete="current-password"/i);
    expect(code).toMatch(/inputmode="numeric"/i);
    expect(code).toMatch(/maxlength="6"/i);
    const tel = /<input[^>]*type="tel"[^>]*>/i.exec(h)?.[0] ?? "";
    expect(tel).toMatch(/autocomplete="tel"/i);
    expect(tel).toMatch(/inputmode="tel"/i);
    expect(h).toContain(`value="${GOOD_PHONE}"`);
  });

  it("телефон после ухода из поля выравнивается, неверный не трогается", () => {
    const a = tree({ phoneText: "9001234567" });
    fire(field(a.els, PERM_STEP_TEXT.phone).props.onBlur);
    expect(a.calls.phone).toEqual([formatPhone(normalizePhone("9001234567")!)]);
    const b = tree({ phoneText: "12" });
    fire(field(b.els, PERM_STEP_TEXT.phone).props.onBlur);
    expect(b.calls.phone).toEqual([]);
    const c = tree();
    fire(field(c.els, PERM_STEP_TEXT.phone).props.onChange, "+7 9");
    expect(c.calls.phone).toEqual(["+7 9"]);
    nothingSent(c.calls);
  });

  it("«Нет доступа?»: есть почта — ссылка «Написать нам»; нет — просьба подключить телефон", () => {
    const a = html({ contact: "help@example.test" });
    expect(a).toContain("mailto:help@example.test");
    expect(a).toContain(PERM_STEP_TEXT.writeUs);
    expect(a).not.toContain(PERM_STEP_TEXT.askConnect);
    const b = html({ contact: null });
    expect(b).not.toContain("mailto:");
    expect(b).toContain(PERM_STEP_TEXT.askConnect);
  });
});

describe("слова шага — те же, что в форме входа", () => {
  // Z4044 (№37): слова прежней формы записаны здесь руками; форма теперь берёт шаг из общего файла и своих копий слов не держит.
  it("заголовок, пояснение, подписи полей и кнопок — дословно как в прежней форме; форма подключает шаг, а не рисует свой", () => {
    expect(PERM_STEP_TEXT.title).toBe("Вход постоянным кодом");
    expect(PERM_STEP_TEXT.lead).toBe("Телефон и постоянный код из 6 цифр, который вам выдали. Бот не нужен.");
    expect(PERM_STEP_TEXT.botOff).toBe("Код из Телеграма пока не подключён — войдите постоянным кодом.");
    expect(PERM_STEP_TEXT.phone).toBe("Телефон");
    expect(PERM_STEP_TEXT.phonePlaceholder).toBe("+7 900 123-45-67");
    expect(PERM_STEP_TEXT.code).toBe("Постоянный код");
    expect(PERM_STEP_TEXT.getTg).toBe("Получить код в Телеграме");
    expect(PERM_STEP_TEXT.writeUs).toBe("Написать нам");
    expect(PERM_STEP_TEXT.askConnect).toBe("Попросите, чтобы вам подключили телефон.");
    expect(FORM).toContain('from "@/components/lk/login/PermanentStep"');
    expect(FORM).toContain("<PermanentStep");
    for (const t of [PERM_STEP_TEXT.title, PERM_STEP_TEXT.lead, PERM_STEP_TEXT.botOff, PERM_STEP_TEXT.getTg, PERM_STEP_TEXT.askConnect]) expect(FORM.includes(t), `в форме своя копия «${t}»`).toBe(false);
  });
});
