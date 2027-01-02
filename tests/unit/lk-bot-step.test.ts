import { readFileSync } from "node:fs";
import React, { createElement, isValidElement, type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import type { BotStepProps } from "@/components/lk/login/BotStep";
import { LOGIN_ERRORS, initialLoginState, loginView, reduceLogin, type LoginEvent, type LoginState } from "@/lib/lk/login-state";

// Z4043 · план Астры №036: шаг «Нет подключения к боту» — есть объяснение и разрешённый запасной способ входа; тест отличает правильное от неправильного.
// Файл назван `.test.ts`, а не `.test.tsx` (как у Z3854): vitest здесь берёт только `tests/unit/**/*.test.ts`; разметка строится через `createElement`.

// tsconfig держит `jsx: preserve` (Next), а vitest собирает tsx «классически»: компоненту нужен глобальный React — так же делает lk-code-step.test.ts.
(globalThis as { React?: unknown }).React = React;
const { BOT_STEP_TEXT, BotStep, botStepModel } = await import("@/components/lk/login/BotStep");

const T0 = 1_800_000_000_000; // «сейчас» — фиксированная метка, не часы машины
const FORM = readFileSync(new URL("../../components/lk/LoginForm.tsx", import.meta.url), "utf8");

const run = (events: LoginEvent[], from: LoginState = initialLoginState): LoginState => events.reduce(reduceLogin, from);
/** Шаг бота сразу после ответа сервера «нужен бот». */
const atBot = (): LoginState => run([{ type: "need-bot" }]);
/** Закрытый вход (429 на запрос кода). */
const closed = (): LoginState => run([{ type: "failed", status: 429, now: T0, retryAfterSec: 120, during: "request" }], atBot());
/** Запрос кода в пути. */
const inFlight = (): LoginState => run([{ type: "submit-phone", phoneText: "9001234567", now: T0 }], atBot());
/** Сбой запроса: «Не получилось. Попробуйте ещё раз.» */
const failed = (): LoginState => run([{ type: "failed", status: 500, now: T0, during: "request" }], atBot());

const props = (state: LoginState, over: Partial<BotStepProps> = {}): BotStepProps => ({
  state, now: T0, botLabel: "@test_bot", botLink: "https://t.me/test_bot", blockedAt: "14:35",
  onReady: () => undefined, onChangePhone: () => undefined, onPerm: () => undefined, ...over,
});
const html = (state: LoginState, over: Partial<BotStepProps> = {}): string => renderToStaticMarkup(createElement(BotStep, props(state, over)));

/** Открытая тег-строка кнопки по её подписи: `<button …>` (без класса) — чтобы видеть `disabled`, `data-loading`. */
const buttonTag = (markup: string, label: string): string => {
  for (const part of markup.split("<button").slice(1)) {
    const inner = part.slice(0, part.indexOf("</button>"));
    if (inner.slice(inner.indexOf(">") + 1).replace(/<[^>]*>/g, "") === label) return inner.slice(0, inner.indexOf(">") + 1).replace(/ class="[^"]*"/, "");
  }
  return "";
};

// Дерево элементов шага без отрисовки: у шага нет хуков, поэтому его можно вызвать как функцию и достать обработчики (`onSubmit`, `onPress`) из пропсов.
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
const tree = (state: LoginState, over: Partial<BotStepProps> = {}): El[] => elements(BotStep(props(state, over)));
const fire = (fn: unknown, ...args: unknown[]): void => (fn as (...a: unknown[]) => void)(...args);
/** Нажать кнопку шага по подписи (`onPress`). */
const press = (els: El[], label: string): void => {
  const b = els.find((e) => typeof e.type !== "string" && textOf(e.props.children) === label);
  expect(b, `кнопка «${label}» есть`).toBeDefined();
  fire(b!.props.onPress);
};
/** Отправить форму (Enter или «Готово»); сообщает, был ли `preventDefault`. */
const submitForm = (els: El[]): boolean => {
  let prevented = false;
  fire(els.find((e) => e.type === "form")!.props.onSubmit, { preventDefault: () => { prevented = true; } });
  return prevented;
};

describe("шаг бота: слова те же, что в форме входа", () => {
  it("заголовок, пояснение, три действия и подписи кнопок записаны дословно; форма берёт шаг из этого файла, а не рисует свой", () => {
    // Z4044 (№37): слова прежней формы записаны здесь руками — шаг обязан с ними совпасть; форма подключает шаг.
    expect(BOT_STEP_TEXT.title).toBe("Подключите Телеграм-бота");
    expect(BOT_STEP_TEXT.lead).toBe("Один раз — чтобы бот знал, куда присылать коды. Номер в боте должен совпадать с тем, который вы дали нам.");
    expect(BOT_STEP_TEXT.openBot).toBe("Открыть бота в Телеграме");
    expect(BOT_STEP_TEXT.submit).toBe("Готово — получить код");
    expect(BOT_STEP_TEXT.changePhone).toBe("Изменить номер");
    expect(BOT_STEP_TEXT.perm).toBe("Войти постоянным кодом");
    expect(FORM).toContain('from "@/components/lk/login/BotStep"');
    expect(FORM).toContain("<BotStep");
    for (const w of [BOT_STEP_TEXT.title, BOT_STEP_TEXT.lead, BOT_STEP_TEXT.submit]) expect(FORM.includes(w), `в форме своя копия «${w}»`).toBe(false);
    const step = readFileSync(new URL("../../components/lk/login/BotStep.tsx", import.meta.url), "utf8");
    expect(step).toContain("Откройте в Телеграме бота");
    expect(step).toContain("Нажмите «Start» (или «Запустить»).");
    expect(step).toContain("Нажмите «Поделиться номером».");
    expect(step).toContain("Слишком много попыток. Вход откроется в ${at}.");
    expect(BOT_STEP_TEXT.blocked("14:35")).toBe("Слишком много попыток. Вход откроется в 14:35.");
  });

  it("три действия подставляют имя бота и идут по порядку: открыть бота, Start, «Поделиться номером»", () => {
    const s = BOT_STEP_TEXT.steps("@test_bot");
    expect(s).toHaveLength(3);
    expect(s[0]).toBe("Откройте в Телеграме бота @test_bot.");
    expect(s[1]).toContain("Start");
    expect(s[2]).toContain("Поделиться номером");
  });

  it("состояние «нужен бот» ведёт на шаг бота и больше ни на что не влияет", () => {
    expect(atBot().step).toBe("bot");
    expect(loginView(atBot(), T0)).toEqual({ view: "bot" });
  });
});

describe("шаг бота: модель", () => {
  it("вход открыт: кнопка активна, не крутится, ошибки нет", () => {
    expect(botStepModel(atBot(), T0)).toEqual({ error: null, blocked: false, busy: false, submitDisabled: false, submitLoading: false, fallbackDisabled: false });
  });

  it("запрос в пути: «Готово» крутится", () => {
    const m = botStepModel(inFlight(), T0);
    expect(m.busy).toBe(true);
    expect(m.submitLoading).toBe(true);
    expect(m.blocked).toBe(false);
  });

  it("вход закрыт: «Готово» неактивна, это не ошибка", () => {
    const m = botStepModel(closed(), T0);
    expect(m.blocked).toBe(true);
    expect(m.submitDisabled).toBe(true);
    expect(m.error).toBeNull();
  });

  it("вход открылся по времени — «Готово» снова активна", () => {
    const m = botStepModel(closed(), T0 + 121_000);
    expect(m.blocked).toBe(false);
    expect(m.submitDisabled).toBe(false);
  });

  it("сбой запроса: текст ошибки тот же, что у формы", () => {
    expect(botStepModel(failed(), T0).error).toBe(LOGIN_ERRORS.server);
  });

  it("запасной способ не отключается ни в одном состоянии", () => {
    for (const s of [atBot(), inFlight(), closed(), failed()]) expect(botStepModel(s, T0).fallbackDisabled).toBe(false);
  });
});

describe("шаг бота: разметка", () => {
  it("есть заголовок, объяснение, три нумерованных действия и строка про запасной вход", () => {
    const h = html(atBot());
    expect(h).toContain('data-step="bot"');
    expect(h).toContain(`>${BOT_STEP_TEXT.title}<`);
    expect(h).toContain(BOT_STEP_TEXT.lead);
    expect(h).toContain("Откройте в Телеграме бота @test_bot.");
    expect(h).toContain("Нажмите «Start» (или «Запустить»).");
    expect(h).toContain("Нажмите «Поделиться номером».");
    for (const n of [1, 2, 3]) expect(h).toMatch(new RegExp(`<span[^>]*aria-hidden[^>]*>${n}</span>`));
    expect(h).toContain(BOT_STEP_TEXT.fallback);
    expect(BOT_STEP_TEXT.fallback).toContain("постоянным кодом");
  });

  it("кнопка «Открыть бота» есть только при ссылке и ведёт по ней", () => {
    const withLink = html(atBot());
    expect(withLink).toContain('href="https://t.me/test_bot"');
    expect(withLink).toContain(BOT_STEP_TEXT.openBot);
    const without = html(atBot(), { botLink: null });
    expect(without).not.toContain(BOT_STEP_TEXT.openBot);
    expect(without).not.toContain("t.me");
    expect(without, "без ссылки объяснение и запасной вход остаются").toContain(BOT_STEP_TEXT.perm);
  });

  it("вход открыт: «Готово» без disabled и без загрузки, запасные кнопки есть, плашек нет", () => {
    const h = html(atBot());
    expect(buttonTag(h, BOT_STEP_TEXT.submit)).toContain('type="submit"');
    expect(buttonTag(h, BOT_STEP_TEXT.submit)).not.toMatch(/disabled|data-loading/);
    expect(buttonTag(h, BOT_STEP_TEXT.changePhone)).not.toBe("");
    expect(buttonTag(h, BOT_STEP_TEXT.perm)).not.toBe("");
    expect(h).not.toContain('role="alert"');
  });

  it("вход закрыт: плашка со временем (role=alert), «Готово» неактивна, запасные кнопки живы", () => {
    const h = html(closed());
    expect(h).toContain(`role="alert"`);
    expect(h).toContain(BOT_STEP_TEXT.blocked("14:35"));
    expect(buttonTag(h, BOT_STEP_TEXT.submit)).toMatch(/disabled/);
    expect(buttonTag(h, BOT_STEP_TEXT.perm)).not.toMatch(/disabled/);
    expect(buttonTag(h, BOT_STEP_TEXT.changePhone)).not.toMatch(/disabled/);
  });

  it("запрос в пути: «Готово» крутится, запасные кнопки живы", () => {
    const h = html(inFlight());
    expect(buttonTag(h, BOT_STEP_TEXT.submit)).toContain("data-loading");
    expect(buttonTag(h, BOT_STEP_TEXT.perm)).not.toMatch(/disabled|data-loading/);
    expect(buttonTag(h, BOT_STEP_TEXT.changePhone)).not.toMatch(/disabled|data-loading/);
  });

  it("сбой запроса: строка ошибки (role=alert) с текстом формы; плашки закрытого входа нет", () => {
    const h = html(failed());
    expect(h).toMatch(new RegExp(`<p[^>]*role="alert"[^>]*>${LOGIN_ERRORS.server.replace(/[.]/g, "\\.")}</p>`));
    expect(h).not.toContain("Слишком много попыток");
  });
});

describe("шаг бота: обработчики", () => {
  it("вход открыт: отправка формы зовёт onReady один раз и гасит переход страницы", () => {
    let n = 0;
    const prevented = submitForm(tree(atBot(), { onReady: () => { n++; } }));
    expect(n).toBe(1);
    expect(prevented).toBe(true);
  });

  it("вход закрыт или запрос в пути: отправка формы onReady НЕ зовёт, но переход страницы гасит", () => {
    for (const s of [closed(), inFlight()]) {
      let n = 0;
      const prevented = submitForm(tree(s, { onReady: () => { n++; } }));
      expect(n).toBe(0);
      expect(prevented).toBe(true);
    }
  });

  it("«Изменить номер» и «Войти постоянным кодом» зовут каждая свой обработчик — в любом состоянии", () => {
    for (const s of [atBot(), closed(), inFlight(), failed()]) {
      const calls: string[] = [];
      const o = { onReady: () => { calls.push("ready"); }, onChangePhone: () => { calls.push("phone"); }, onPerm: () => { calls.push("perm"); } };
      press(tree(s, o), BOT_STEP_TEXT.changePhone);
      press(tree(s, o), BOT_STEP_TEXT.perm);
      expect(calls).toEqual(["phone", "perm"]);
    }
  });
});
