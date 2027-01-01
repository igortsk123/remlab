import { readFileSync } from "node:fs";
import React, { createElement } from "react";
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
