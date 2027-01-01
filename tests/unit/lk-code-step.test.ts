import { readFileSync } from "node:fs";
import React, { createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { CodeStepProps } from "@/components/lk/login/CodeStep";
import { LOCK_FALLBACK_SEC, LOGIN_ERRORS, RESEND_SEC, initialLoginState, loginView, reduceLogin, type LoginEvent, type LoginState } from "@/lib/lk/login-state";

// Z3854 · план Астры №034: общий шаг «Введите код» — повтор и истечение соответствуют ответу сервера; тест отличает правильное от неправильного.
// Файл назван `.test.ts`, а не `.test.tsx`, как у Z3172: vitest здесь берёт только `tests/unit/**/*.test.ts`; разметка строится через `createElement`.

// tsconfig держит `jsx: preserve` (Next), а vitest собирает tsx «классически»: компоненту нужен глобальный React — так же делает copy-button.test.ts.
(globalThis as { React?: unknown }).React = React;
const { CODE_LENGTH, CODE_MINUTES, CODE_STEP_TEXT, CodeStep, codeInput, codeStepModel } = await import("@/components/lk/login/CodeStep");

const T0 = 1_800_000_000_000; // «сейчас» — фиксированная метка, не часы машины
const SERVER = readFileSync(new URL("../../lib/lk/login-code.ts", import.meta.url), "utf8");
const serverConst = (name: string): number => Number(new RegExp(`export const ${name} = (\\d+);`).exec(SERVER)?.[1]);

const run = (events: LoginEvent[], from: LoginState = initialLoginState): LoginState => events.reduce(reduceLogin, from);
/** Шаг кода сразу после ответа сервера «код ушёл»: до повтора 60 секунд. */
const afterSent = (): LoginState => run([{ type: "code-sent" }]);
const ticks = (s: LoginState, n: number): LoginState => run(Array.from({ length: n }, (_, i) => ({ type: "tick" as const, now: T0 + (i + 1) * 1000 })), s);

const props = (state: LoginState, over: Partial<CodeStepProps> = {}): CodeStepProps => ({
  state, now: T0, phoneText: "9001234567", botLabel: "@test_bot", botLink: "https://t.me/test_bot", blockedAt: "14:35", code: "",
  onCodeChange: () => undefined, onSubmit: () => undefined, onResend: () => undefined, onChangePhone: () => undefined, onPerm: () => undefined, ...over,
});
const html = (state: LoginState, over: Partial<CodeStepProps> = {}): string => renderToStaticMarkup(createElement(CodeStep, props(state, over)));
const tag = (markup: string, re: RegExp): string => re.exec(markup)?.[0] ?? "";

/** Открытая тег-строка кнопки по её подписи: `<button …>` (без класса) — чтобы видеть `disabled`, `data-loading`. */
const buttonTag = (markup: string, label: string): string => {
  for (const part of markup.split("<button").slice(1)) {
    const inner = part.slice(0, part.indexOf("</button>"));
    if (inner.slice(inner.indexOf(">") + 1).replace(/<[^>]*>/g, "") === label) return inner.slice(0, inner.indexOf(">") + 1).replace(/ class="[^"]*"/, "");
  }
  return "";
};

// Дерево элементов шага без отрисовки: у шага нет хуков, поэтому его можно вызвать как функцию и достать обработчики (`onSubmit`, `onPress`, `onChange`) из пропсов.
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
const tree = (state: LoginState, over: Partial<CodeStepProps> = {}): El[] => elements(CodeStep(props(state, over)));
const fire = (fn: unknown, ...args: unknown[]): void => (fn as (...a: unknown[]) => void)(...args);
/** Нажать кнопку шага по подписи (`onPress`). */
const press = (els: El[], label: string): void => {
  const b = els.find((e) => typeof e.type !== "string" && textOf(e.props.children) === label);
  expect(b, `кнопка «${label}» есть`).toBeDefined();
  fire(b!.props.onPress);
};
/** Отправить форму (Enter или «Войти»); сообщает, был ли `preventDefault`. */
const submitForm = (els: El[]): boolean => {
  let prevented = false;
  fire(els.find((e) => e.type === "form")!.props.onSubmit, { preventDefault: () => { prevented = true; } });
  return prevented;
};
/** Ввести в поле кода. */
const typeCode = (els: El[], raw: string): void => fire(els.find((e) => typeof e.type !== "string" && "onChange" in e.props)!.props.onChange, raw);

/** Состояния для разметки: открыт вход (отсчёт повтора прошёл), закрыт вход (429), запрос в пути. */
const open = (): LoginState => ticks(afterSent(), RESEND_SEC);
const closed = (): LoginState => run([{ type: "failed", status: 429, now: T0, retryAfterSec: 120, during: "request" }], open());
const inFlight = (): LoginState => run([{ type: "resend", now: T0 }], open());

describe("шаг кода: сроки как на сервере", () => {
  it("повтор — столько же секунд, сколько ждёт сервер между кодами", () => {
    expect(serverConst("TG_RESEND_SEC")).toBeGreaterThan(0);
    expect(RESEND_SEC).toBe(serverConst("TG_RESEND_SEC"));
    expect(afterSent().resendIn).toBe(serverConst("TG_RESEND_SEC"));
  });

  it("истечение кода — столько же минут, сколько ставит сервер; это же слово в тексте шага", () => {
    expect(serverConst("TG_CODE_MINUTES")).toBeGreaterThan(0);
    expect(CODE_MINUTES).toBe(serverConst("TG_CODE_MINUTES"));
    expect(CODE_STEP_TEXT.lifetime).toBe(`Он действует ${serverConst("TG_CODE_MINUTES")} минут и сработает один раз.`);
    expect(html(afterSent())).toContain(`Он действует ${serverConst("TG_CODE_MINUTES")} минут`);
  });

  it("длина кода — 6 цифр, как у сервера (`CODE_RE`)", () => {
    expect(SERVER).toContain("export const CODE_RE = /^\\d{6}$/;");
    expect(CODE_LENGTH).toBe(6);
  });
});

describe("шаг кода: повтор", () => {
  it("после «код ушёл» — обратный отсчёт, кнопки повтора нет", () => {
    const m = codeStepModel(afterSent(), T0);
    expect(m.resend).toEqual({ kind: "wait", seconds: RESEND_SEC });
    const markup = html(afterSent());
    expect(markup).toContain(`Отправить код ещё раз можно через ${RESEND_SEC}\u00A0с`);
    expect(markup).not.toContain(`>${CODE_STEP_TEXT.resend}<`);
  });

  it("ровно через RESEND_SEC секунд отсчёта появляется кнопка, секундой раньше — ещё нет", () => {
    expect(codeStepModel(ticks(afterSent(), RESEND_SEC - 1), T0).resend).toEqual({ kind: "wait", seconds: 1 });
    const done = codeStepModel(ticks(afterSent(), RESEND_SEC), T0);
    expect(done.resend).toEqual({ kind: "button", disabled: false });
    const markup = html(ticks(afterSent(), RESEND_SEC));
    expect(markup).toContain(`>${CODE_STEP_TEXT.resend}<`);
    expect(tag(markup, /<button[^>]*>(?=Отправить код ещё раз<)/)).not.toMatch(/disabled/);
  });

  it("повтор ушёл — запрос в пути: кнопка «Войти» крутится, «Отправить ещё раз» не нажать", () => {
    const s = run([{ type: "resend", now: T0 }], ticks(afterSent(), RESEND_SEC));
    expect(s.waiting).toBe(true);
    expect(codeStepModel(s, T0)).toMatchObject({ busy: true, submitLoading: true, resend: { kind: "button", disabled: true } });
  });

  it("новый «код ушёл» после повтора снова запускает полный отсчёт", () => {
    const s = run([{ type: "resend", now: T0 }, { type: "code-sent" }], ticks(afterSent(), RESEND_SEC));
    expect(codeStepModel(s, T0).resend).toEqual({ kind: "wait", seconds: RESEND_SEC });
  });

  it("отсчёт идёт и под ошибкой поля: «Неверный код» не прячет, сколько ждать повтора", () => {
    const s = run([{ type: "failed", status: 401, now: T0, way: "tg", during: "check" }], ticks(afterSent(), 23));
    const m = codeStepModel(s, T0);
    expect(m.error).toBe(LOGIN_ERRORS.wrongTg);
    expect(m.resend).toEqual({ kind: "wait", seconds: RESEND_SEC - 23 });
  });
});

describe("шаг кода: ответ сервера → что видно", () => {
  it("401 на шаге кода — «Неверный код…» под полем, вход не закрыт, кнопка «Войти» активна", () => {
    const s = run([{ type: "failed", status: 401, now: T0, way: "tg", during: "check" }], afterSent());
    expect(codeStepModel(s, T0)).toMatchObject({ error: "Неверный код. Проверьте код из бота или введите постоянный код.", blocked: false, submitDisabled: false });
    expect(html(s)).toContain("Неверный код. Проверьте код из бота или введите постоянный код.");
  });

  it("429 с сроком в ответе — вход закрыт ровно на этот срок, не на стандартные 60 секунд", () => {
    const s = run([{ type: "failed", status: 429, now: T0, retryAfterSec: 37, during: "request" }], ticks(afterSent(), RESEND_SEC));
    expect(loginView(s, T0)).toEqual({ view: "blocked", secondsLeft: 37 });
    expect(codeStepModel(s, T0 + 36_000).blocked).toBe(true);
    expect(codeStepModel(s, T0 + 37_000).blocked).toBe(false);
  });

  it("429 «вход закрыт» без срока — 15 минут; закрытый вход — не ошибка поля, кнопки неактивны", () => {
    const s = run([{ type: "failed", status: 429, now: T0, locked: true, during: "check" }], afterSent());
    expect(loginView(s, T0)).toEqual({ view: "blocked", secondsLeft: LOCK_FALLBACK_SEC });
    const m = codeStepModel(s, T0);
    expect(m).toMatchObject({ error: null, blocked: true, submitDisabled: true });
    const markup = html(s);
    expect(markup).toContain("Слишком много попыток. Вход откроется в 14:35.");
    expect(tag(markup, /<button[^>]*type="submit"[^>]*>/)).toMatch(/disabled/);
  });

  it("закрытый вход с прошедшим отсчётом повтора: кнопка повтора есть, но неактивна", () => {
    const s = run([{ type: "failed", status: 429, now: T0, retryAfterSec: 120, during: "request" }], ticks(afterSent(), RESEND_SEC));
    expect(codeStepModel(s, T0).resend).toEqual({ kind: "button", disabled: true });
  });

  it("5xx и обрыв связи — «Не получилось…», шаг остаётся шагом кода", () => {
    for (const e of [{ type: "failed", status: 503, now: T0, during: "check" }, { type: "network-error" }] as const) {
      const s = run([e], afterSent());
      expect(s.step).toBe("code");
      expect(codeStepModel(s, T0).error).toBe("Не получилось. Попробуйте ещё раз.");
    }
  });
});

describe("шаг кода: ввод", () => {
  it("только цифры и не больше шести; на шестой цифре отправка уходит сама", () => {
    const open = { busy: false, blocked: false };
    expect(codeInput("12a-3 4", open)).toEqual({ digits: "1234", autoSubmit: false });
    expect(codeInput("1234567", open)).toEqual({ digits: "123456", autoSubmit: true });
    expect(codeInput("123 456", open)).toEqual({ digits: "123456", autoSubmit: true });
    expect(codeInput("", open)).toEqual({ digits: "", autoSubmit: false });
  });

  it("запрос уже в пути или вход закрыт — шесть цифр сами не уходят", () => {
    expect(codeInput("123456", { busy: true, blocked: false }).autoSubmit).toBe(false);
    expect(codeInput("123456", { busy: false, blocked: true }).autoSubmit).toBe(false);
  });
});

describe("шаг кода: разметка", () => {
  it("телефон показан отформатированным, бот и ссылка на него названы", () => {
    const markup = html(afterSent());
    expect(markup).toContain("+7 900 123-45-67");
    expect(markup).toContain("@test_bot");
    expect(markup).toContain('href="https://t.me/test_bot"');
    expect(markup).toContain(CODE_STEP_TEXT.title);
    expect(markup).toContain(CODE_STEP_TEXT.changePhone);
    expect(markup).toContain(CODE_STEP_TEXT.perm);
  });

  it("нет ссылки на бота — кнопки «Открыть бота» нет; телефон не распознан — показан как введён", () => {
    const markup = html(afterSent(), { botLink: null, phoneText: "не телефон" });
    expect(markup).not.toContain(CODE_STEP_TEXT.openBot);
    expect(markup).toContain("не телефон");
  });

  it("поле кода подписано, с подсказкой «6 цифр», цифровой клавиатурой и автозаполнением кода", () => {
    const markup = html(afterSent());
    expect(markup).toContain(CODE_STEP_TEXT.field);
    expect(tag(markup, /<input[^>]*>/)).toMatch(/inputmode="numeric"/i);
    expect(tag(markup, /<input[^>]*>/)).toMatch(/autocomplete="one-time-code"/i);
    expect(tag(markup, /<input[^>]*>/)).toMatch(/maxlength="6"/i);
    expect(tag(markup, /<input[^>]*>/)).toMatch(/placeholder="6 цифр"/);
  });

  it("ошибка поля — у поля отмечена (`aria-invalid`), без ошибки — нет", () => {
    const bad = html(run([{ type: "failed", status: 401, now: T0, way: "tg", during: "check" }], afterSent()));
    expect(tag(bad, /<input[^>]*>/)).toMatch(/aria-invalid="true"/);
    expect(tag(html(afterSent()), /<input[^>]*>/)).not.toMatch(/aria-invalid="true"/);
  });

  it("одинаковый вход — одинаковая разметка (без часов и случайных чисел)", () => {
    expect(html(afterSent())).toBe(html(afterSent()));
  });
});

// Z3854, круг 1 (вердикт p5): слова и отключённость — по разметке, а не по модели; слова — литералами из `components/lk/LoginForm.tsx` (шаг «code», строки 256–279),
// а не через `CODE_STEP_TEXT` (иначе тест сверял бы слова сам с собой).
describe("шаг кода: слова как в LoginForm (литералы)", () => {
  it("заголовок, подпись поля, подсказка, кнопки и ссылка на бота", () => {
    const markup = html(afterSent());
    const text = markup.replace(/<[^>]*>/g, "");
    expect(text).toContain("Введите код из Телеграма");
    expect(text).toContain("Код из Телеграма или постоянный код");
    expect(markup).toContain('placeholder="6 цифр"');
    expect(text).toContain("Он действует 10 минут и сработает один раз.");
    expect(buttonTag(markup, "Войти")).not.toBe("");
    expect(text).toContain("Открыть бота в Телеграме");
    expect(text).toContain("Изменить номер");
    expect(text).toContain("Войти постоянным кодом");
    expect(text).toContain("Отправить код ещё раз можно через 60\u00A0с");
  });

  it("кнопка повтора после отсчёта и плашка закрытого входа — те же слова", () => {
    expect(buttonTag(html(open()), "Отправить код ещё раз")).not.toBe("");
    expect(html(closed()).replace(/<[^>]*>/g, "")).toContain("Слишком много попыток. Вход откроется в 14:35.");
  });

  it("заголовок один и размечен как заголовок первого уровня", () => {
    expect(html(afterSent())).toMatch(/<div role="heading" aria-level="1"[^>]*>Введите код из Телеграма<\/div>/);
  });
});

describe("шаг кода: отключённость и загрузка — в разметке кнопок", () => {
  it("вход открыт: ни «Войти», ни повтор, ни «Изменить номер», ни «Войти постоянным кодом» не отключены и не крутятся", () => {
    const markup = html(open());
    for (const label of ["Войти", "Отправить код ещё раз", "Изменить номер", "Войти постоянным кодом"]) {
      const t = buttonTag(markup, label);
      expect(t, `кнопка «${label}» есть`).not.toBe("");
      expect(t, `«${label}» не отключена`).not.toMatch(/disabled/);
      expect(t, `«${label}» не крутится`).not.toMatch(/data-loading/);
    }
  });

  it("вход закрыт (429), отсчёт повтора прошёл: «Войти» и «Отправить код ещё раз» отключены в разметке, «Изменить номер» и «Войти постоянным кодом» — нет", () => {
    const markup = html(closed());
    expect(buttonTag(markup, "Войти")).toMatch(/ disabled=""/);
    expect(buttonTag(markup, "Отправить код ещё раз")).toMatch(/ disabled=""/);
    expect(buttonTag(markup, "Изменить номер")).not.toMatch(/disabled/);
    expect(buttonTag(markup, "Войти постоянным кодом")).not.toMatch(/disabled/);
    expect(buttonTag(markup, "Войти")).not.toMatch(/data-loading/);   // закрытый вход — не «ожидание»
  });

  it("запрос в пути: «Войти» крутится (`data-loading`), повтор отключён; выход с шага («Изменить номер», «Войти постоянным кодом») доступен", () => {
    const markup = html(inFlight());
    expect(buttonTag(markup, "Войти")).toMatch(/data-loading="true"/);
    expect(buttonTag(markup, "Отправить код ещё раз")).toMatch(/ disabled=""/);
    expect(buttonTag(markup, "Изменить номер")).not.toMatch(/disabled/);
    expect(buttonTag(markup, "Войти постоянным кодом")).not.toMatch(/disabled/);
  });

  it("плашка закрытого входа — `role=\"alert\"`, только при закрытом входе", () => {
    expect(html(closed())).toMatch(/<p role="alert"[^>]*>Слишком много попыток\. Вход откроется в 14:35\.<\/p>/);
    expect(html(open())).not.toContain('role="alert"');
    expect(html(inFlight())).not.toContain('role="alert"');
  });

  it("обратный отсчёт повтора — `role=\"status\"`, пока идёт", () => {
    expect(html(afterSent())).toMatch(/<p role="status"[^>]*>Отправить код ещё раз можно через 60\u00A0с<\/p>/);
    expect(html(open())).not.toContain('role="status"');
  });
});

describe("шаг кода: что уходит наружу (обработчики из пропсов)", () => {
  it("«Войти» / Enter при открытом входе — `onSubmit` с набранным кодом, страница не перезагружается", () => {
    const sent: string[] = [];
    const els = tree(open(), { code: "123456", onSubmit: (c) => sent.push(c) });
    expect(submitForm(els)).toBe(true);   // preventDefault
    expect(sent).toEqual(["123456"]);
  });

  it("вход закрыт — форма не отправляется (но страница не перезагружается)", () => {
    const sent: string[] = [];
    const els = tree(closed(), { code: "123456", onSubmit: (c) => sent.push(c) });
    expect(submitForm(els)).toBe(true);
    expect(sent).toEqual([]);
  });

  it("запрос уже в пути — повторная отправка не уходит", () => {
    const sent: string[] = [];
    const els = tree(inFlight(), { code: "123456", onSubmit: (c) => sent.push(c) });
    expect(submitForm(els)).toBe(true);
    expect(sent).toEqual([]);
  });

  it("кнопки шага зовут свои обработчики: повтор, смена номера, постоянный код — по одному разу и каждая свой", () => {
    const calls: string[] = [];
    const els = tree(open(), { onResend: () => calls.push("resend"), onChangePhone: () => calls.push("phone"), onPerm: () => calls.push("perm") });
    press(els, "Отправить код ещё раз");
    press(els, "Изменить номер");
    press(els, "Войти постоянным кодом");
    expect(calls).toEqual(["resend", "phone", "perm"]);
  });

  it("поле кода: вводится только цифры (`onCodeChange`), на шестой цифре отправка сама (`onSubmit`), пока запрос не в пути и вход открыт", () => {
    const changes: string[] = [];
    const sent: string[] = [];
    const over = { onCodeChange: (d: string) => changes.push(d), onSubmit: (c: string) => sent.push(c) };
    typeCode(tree(open(), over), "12a3");
    expect(changes).toEqual(["123"]);
    expect(sent).toEqual([]);
    typeCode(tree(open(), over), "123 456");
    expect(changes).toEqual(["123", "123456"]);
    expect(sent).toEqual(["123456"]);
    typeCode(tree(inFlight(), over), "654321");   // запрос в пути: цифры принимаются, отправки нет
    typeCode(tree(closed(), over), "111111");   // вход закрыт: то же
    expect(changes).toEqual(["123", "123456", "654321", "111111"]);
    expect(sent).toEqual(["123456"]);
  });

  it("поле кода получает фокус при появлении шага (`autoFocus`)", () => {
    const field = tree(afterSent()).find((e) => typeof e.type !== "string" && "onChange" in e.props)!;
    expect(field.props.autoFocus).toBe(true);
  });
});
