import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { loginStepSource } from "./_lk-login-source";
import {
  LOCK_FALLBACK_SEC,
  LOGIN_ERRORS,
  RESEND_SEC,
  TOO_MANY_FALLBACK_SEC,
  initialLoginState,
  loginView,
  reduceLogin,
  type LoginEvent,
  type LoginState,
} from "@/lib/lk/login-state";

// О3 · 031: состояния формы входа. Шесть видов экрана — телефон, ожидание, код, повтор, ошибка, блокировка — плюс шаги «бот» и «постоянный код».
const T0 = 1_000_000;
const run = (events: LoginEvent[], from: LoginState = initialLoginState) => events.reduce(reduceLogin, from);
const OK_PHONE = "+7 900 123-45-67";

/** Дойти до шага кода: телефон принят, ответ «ушёл». */
const atCode = () => run([{ type: "submit-phone", phoneText: OK_PHONE, now: T0 }, { type: "code-sent" }]);

describe("вход: шесть видов экрана", () => {
  it("телефон: начало формы, ничего не ждём, ошибки нет", () => {
    expect(loginView(initialLoginState, T0)).toEqual({ view: "phone" });
  });

  it("ожидание: верный телефон — запрос ушёл, кнопка неактивна; повторное нажатие запрос второй раз не отправляет", () => {
    const s = run([{ type: "submit-phone", phoneText: OK_PHONE, now: T0 }]);
    expect(loginView(s, T0)).toEqual({ view: "waiting", step: "phone" });
    expect(reduceLogin(s, { type: "submit-phone", phoneText: OK_PHONE, now: T0 })).toBe(s);
  });

  it("код: ответ «ушёл» — шаг кода и счётчик на минуту", () => {
    const s = atCode();
    expect(s.resendIn).toBe(RESEND_SEC);
    expect(RESEND_SEC).toBe(60);
    expect(loginView(s, T0)).toEqual({ view: "code", resendIn: 60 });
  });

  it("повтор: пока минута не прошла — «повторить» не работает; через 60 секунд видно «повтор» и он уводит в ожидание на шаге кода", () => {
    let s = atCode();
    expect(reduceLogin(s, { type: "resend", now: T0 })).toBe(s);
    for (let i = 0; i < RESEND_SEC - 1; i++) s = reduceLogin(s, { type: "tick", now: T0 });
    expect(loginView(s, T0)).toEqual({ view: "code", resendIn: 1 });
    s = reduceLogin(s, { type: "tick", now: T0 });
    expect(loginView(s, T0)).toEqual({ view: "resend" });
    s = reduceLogin(s, { type: "resend", now: T0 });
    expect(loginView(s, T0)).toEqual({ view: "waiting", step: "code" });
    s = reduceLogin(s, { type: "code-sent" });
    expect(loginView(s, T0)).toEqual({ view: "code", resendIn: RESEND_SEC });
  });

  it("ошибка: пустое и кривое поле дают разные подсказки и в ожидание не уходят", () => {
    const empty = run([{ type: "submit-phone", phoneText: "  ", now: T0 }]);
    expect(loginView(empty, T0)).toEqual({ view: "error", step: "phone", error: "emptyPhone", message: LOGIN_ERRORS.emptyPhone });
    const bad = run([{ type: "submit-phone", phoneText: "12345", now: T0 }]);
    expect(loginView(bad, T0)).toMatchObject({ view: "error", error: "badPhone" });
    expect(bad.waiting).toBe(false);
    const noCode = reduceLogin(atCode(), { type: "submit-code", code: "", now: T0 });
    expect(loginView(noCode, T0)).toMatchObject({ view: "error", step: "code", error: "emptyCode" });
    const shortCode = reduceLogin(atCode(), { type: "submit-code", code: "12345", now: T0 });
    expect(loginView(shortCode, T0)).toMatchObject({ view: "error", error: "badCode" });
    const letters = reduceLogin(atCode(), { type: "submit-code", code: "12a456", now: T0 });
    expect(loginView(letters, T0)).toMatchObject({ view: "error", error: "badCode" });
  });

  it("ошибка сервера: 401 — разные слова для кода из бота и постоянного; экран не выдаёт, подключён ли телефон", () => {
    const sent = reduceLogin(atCode(), { type: "submit-code", code: "123456", now: T0 });
    expect(loginView(sent, T0)).toEqual({ view: "waiting", step: "code" });
    const tg = reduceLogin(sent, { type: "failed", status: 401, now: T0, way: "tg" });
    const perm = reduceLogin(sent, { type: "failed", status: 401, now: T0, way: "perm" });
    expect(loginView(tg, T0)).toMatchObject({ view: "error", error: "wrongTg", message: LOGIN_ERRORS.wrongTg });
    expect(loginView(perm, T0)).toMatchObject({ view: "error", error: "wrong", message: LOGIN_ERRORS.wrong });
    expect(tg.waiting).toBe(false);
    expect(loginView(reduceLogin(sent, { type: "failed", status: 500, now: T0 }), T0)).toMatchObject({ error: "server" });
    expect(loginView(reduceLogin(sent, { type: "network-error" }), T0)).toMatchObject({ error: "server" });
    // 400: «плохой телефон» — только у запроса кода; у проверки кода (шаг кода, шаг постоянного кода) — «Не получилось», как в форме
    expect(loginView(reduceLogin(sent, { type: "failed", status: 400, now: T0, during: "check", way: "tg" }), T0)).toMatchObject({ error: "server", message: LOGIN_ERRORS.server });
    expect(loginView(reduceLogin(sent, { type: "failed", status: 400, now: T0 }), T0)).toMatchObject({ error: "server" });
    expect(LOGIN_ERRORS.wrong).not.toMatch(/подключ|не найден|нет такого/i);
  });

  it("блокировка: 429 — не ошибка поля, а время; срок из ответа важнее запасного; запросы не уходят; потом вход открывается", () => {
    const sent = run([{ type: "submit-phone", phoneText: OK_PHONE, now: T0 }]);
    const withSrv = reduceLogin(sent, { type: "failed", status: 429, now: T0, retryAfterSec: 120 });
    expect(withSrv.error).toBeNull();
    expect(loginView(withSrv, T0 + 1000)).toEqual({ view: "blocked", secondsLeft: 119 });
    expect(reduceLogin(withSrv, { type: "submit-phone", phoneText: OK_PHONE, now: T0 + 1000 })).toBe(withSrv);
    expect(reduceLogin(withSrv, { type: "submit-code", code: "123456", now: T0 + 1000 })).toBe(withSrv);
    const locked = reduceLogin(sent, { type: "failed", status: 429, now: T0, locked: true });
    expect(loginView(locked, T0)).toEqual({ view: "blocked", secondsLeft: LOCK_FALLBACK_SEC });
    const flood = reduceLogin(sent, { type: "failed", status: 429, now: T0 });
    expect(loginView(flood, T0)).toEqual({ view: "blocked", secondsLeft: TOO_MANY_FALLBACK_SEC });
    expect(LOCK_FALLBACK_SEC).toBe(900);
    const zero = reduceLogin(sent, { type: "failed", status: 429, now: T0, retryAfterSec: 0 });
    expect(zero.blockedUntil).toBe(T0 + TOO_MANY_FALLBACK_SEC * 1000);
    const open = reduceLogin(withSrv, { type: "tick", now: T0 + 120_000 });
    expect(open.blockedUntil).toBeNull();
    expect(loginView(open, T0 + 120_000)).toEqual({ view: "phone" });
    expect(reduceLogin(open, { type: "submit-phone", phoneText: OK_PHONE, now: T0 + 120_000 }).waiting).toBe(true);
  });
});

describe("вход: ответ 400 по запросу", () => {
  it("шаг телефона: запрос кода получил 400 — «проверьте номер»", () => {
    const s = run([{ type: "submit-phone", phoneText: OK_PHONE, now: T0 }, { type: "failed", status: 400, now: T0, during: "request" }]);
    expect(loginView(s, T0)).toMatchObject({ view: "error", step: "phone", error: "badPhone", message: LOGIN_ERRORS.badPhone });
    expect(s.waiting).toBe(false);
  });
  it("шаг кода: «повторить» — тот же запрос кода, 400 даёт «проверьте номер» (в форме это та же `requestCode`)", () => {
    let s = atCode();
    for (let i = 0; i < RESEND_SEC; i++) s = reduceLogin(s, { type: "tick", now: T0 });
    s = run([{ type: "resend", now: T0 }, { type: "failed", status: 400, now: T0, during: "request" }], s);
    expect(loginView(s, T0)).toMatchObject({ view: "error", step: "code", error: "badPhone" });
  });
  it("шаг кода: проверка кода получила 400 — «Не получилось», не «проверьте номер»", () => {
    const s = run([{ type: "submit-code", code: "123456", now: T0 }, { type: "failed", status: 400, now: T0, during: "check", way: "tg" }], atCode());
    expect(loginView(s, T0)).toMatchObject({ view: "error", step: "code", error: "server", message: LOGIN_ERRORS.server });
  });
  it("шаг постоянного кода: проверка кода получила 400 — «Не получилось»", () => {
    const perm = run([{ type: "submit-phone", phoneText: OK_PHONE, now: T0 }, { type: "bot-off" }]);
    const s = run([{ type: "submit-code", code: "123456", now: T0 }, { type: "failed", status: 400, now: T0, during: "check", way: "perm" }], perm);
    expect(loginView(s, T0)).toMatchObject({ view: "error", step: "perm", error: "server", message: LOGIN_ERRORS.server });
  });
});

describe("вход: границы времени", () => {
  const blockedAt = (until: number): LoginState => ({ step: "phone", waiting: false, error: null, resendIn: 0, blockedUntil: until });
  it("ровно в срок вход открыт: в момент blockedUntil блокировки нет, запрос уходит, часы снимают закрытие", () => {
    const s = blockedAt(T0 + 5000);
    expect(loginView(s, T0 + 4999).view).toBe("blocked");
    expect(loginView(s, T0 + 5000)).toEqual({ view: "phone" });
    expect(reduceLogin(s, { type: "submit-phone", phoneText: OK_PHONE, now: T0 + 5000 }).waiting).toBe(true);
    expect(reduceLogin(s, { type: "submit-phone", phoneText: OK_PHONE, now: T0 + 4999 })).toBe(s);
    expect(reduceLogin(s, { type: "submit-code", code: "123456", now: T0 + 5000 }).waiting).toBe(true);
    expect(reduceLogin(s, { type: "tick", now: T0 + 5000 }).blockedUntil).toBeNull();
    expect(reduceLogin(s, { type: "tick", now: T0 + 4999 }).blockedUntil).toBe(T0 + 5000);
  });
  it("«повторить» тоже открыт ровно в срок", () => {
    const s: LoginState = { step: "code", waiting: false, error: null, resendIn: 0, blockedUntil: T0 + 5000 };
    expect(reduceLogin(s, { type: "resend", now: T0 + 4999 })).toBe(s);
    expect(reduceLogin(s, { type: "resend", now: T0 + 5000 }).waiting).toBe(true);
  });
  it("секунд до открытия — вверх: 1 мс = 1 с, 1001 мс = 2 с, 59 001 мс = 60 с, 60 000 мс = 60 с", () => {
    const left = (ms: number) => loginView(blockedAt(T0 + ms), T0);
    expect(left(1)).toEqual({ view: "blocked", secondsLeft: 1 });
    expect(left(1000)).toEqual({ view: "blocked", secondsLeft: 1 });
    expect(left(1001)).toEqual({ view: "blocked", secondsLeft: 2 });
    expect(left(1500)).toEqual({ view: "blocked", secondsLeft: 2 });
    expect(left(59_001)).toEqual({ view: "blocked", secondsLeft: 60 });
    expect(left(60_000)).toEqual({ view: "blocked", secondsLeft: 60 });
  });
});

describe("вход: код с пробелами", () => {
  it("пробелы по краям — не часть кода: «123456 » и « 123456» принимаются", () => {
    for (const code of ["123456 ", " 123456", "\t123456\n"]) {
      expect(reduceLogin(atCode(), { type: "submit-code", code, now: T0 }).waiting).toBe(true);
    }
  });
  it("пробел внутри — не код: «12345 6» и «123 456» дают «6 цифр»", () => {
    for (const code of ["12345 6", "123 456"]) {
      expect(loginView(reduceLogin(atCode(), { type: "submit-code", code, now: T0 }), T0)).toMatchObject({ view: "error", error: "badCode" });
    }
  });
  it("только пробелы — пустое поле", () => {
    expect(loginView(reduceLogin(atCode(), { type: "submit-code", code: "   ", now: T0 }), T0)).toMatchObject({ view: "error", error: "emptyCode" });
  });
});

describe("вход: два других шага и порядок показа", () => {
  it("«нужен бот» и «бота нет — постоянный код» — свои шаги, а «назад» возвращает к телефону без ошибки", () => {
    const sent = run([{ type: "submit-phone", phoneText: OK_PHONE, now: T0 }]);
    expect(loginView(reduceLogin(sent, { type: "need-bot" }), T0)).toEqual({ view: "bot" });
    expect(loginView(reduceLogin(sent, { type: "bot-off" }), T0)).toEqual({ view: "perm" });
    const back = reduceLogin(reduceLogin(atCode(), { type: "submit-code", code: "1", now: T0 }), { type: "go", step: "phone" });
    expect(loginView(back, T0)).toEqual({ view: "phone" });
    expect(back.resendIn).toBe(0);
  });

  it("блокировка перекрывает ожидание и ошибку; ожидание перекрывает ошибку", () => {
    const s: LoginState = { step: "code", waiting: true, error: "wrong", resendIn: 5, blockedUntil: T0 + 5000 };
    expect(loginView(s, T0).view).toBe("blocked");
    expect(loginView({ ...s, blockedUntil: null }, T0).view).toBe("waiting");
    expect(loginView({ ...s, blockedUntil: null, waiting: false }, T0).view).toBe("error");
  });

  it("повтор не работает вне шага кода, во время ожидания и при блокировке", () => {
    const phone = { ...initialLoginState };
    expect(reduceLogin(phone, { type: "resend", now: T0 })).toBe(phone);
    const waiting: LoginState = { step: "code", waiting: true, error: null, resendIn: 0, blockedUntil: null };
    expect(reduceLogin(waiting, { type: "resend", now: T0 })).toBe(waiting);
    const blocked: LoginState = { step: "code", waiting: false, error: null, resendIn: 0, blockedUntil: T0 + 9000 };
    expect(reduceLogin(blocked, { type: "resend", now: T0 })).toBe(blocked);
  });

  it("счётчик не уходит ниже нуля", () => {
    const s = run([{ type: "tick", now: T0 }, { type: "tick", now: T0 }]);
    expect(s.resendIn).toBe(0);
  });
});

// Z3846 (доработка Z2845 по вердикту p23): три дыры, которые не видел прежний тест.
describe("вход: код ровно из шести цифр, срок блокировки и ошибка при закрытии", () => {
  it("код длиннее шести цифр — «Код — это 6 цифр», запрос не уходит; ровно шесть — уходит", () => {
    for (const code of ["1234567", "12345678", "0000000", "1234567890"]) {
      const s = reduceLogin(atCode(), { type: "submit-code", code, now: T0 });
      expect(s.waiting).toBe(false);
      expect(loginView(s, T0)).toMatchObject({ view: "error", error: "badCode", message: LOGIN_ERRORS.badCode });
    }
    expect(reduceLogin(atCode(), { type: "submit-code", code: "123456", now: T0 }).waiting).toBe(true);
  });

  it("срок из ответа меньше секунды или отрицательный — вход всё равно закрыт минимум на секунду", () => {
    const sent = run([{ type: "submit-phone", phoneText: OK_PHONE, now: T0 }]);
    for (const retryAfterSec of [-5, 0.4]) {
      const s = reduceLogin(sent, { type: "failed", status: 429, now: T0, retryAfterSec });
      expect(s.blockedUntil).toBe(T0 + 1000);
      expect(loginView(s, T0)).toEqual({ view: "blocked", secondsLeft: 1 });
      expect(reduceLogin(s, { type: "submit-phone", phoneText: OK_PHONE, now: T0 })).toBe(s);
    }
  });

  it("429 снимает прежнюю ошибку поля: после открытия входа старый текст ошибки не возвращается", () => {
    const withError = reduceLogin(atCode(), { type: "submit-code", code: "12", now: T0 });
    expect(withError.error).toBe("badCode");
    const closed = reduceLogin(withError, { type: "failed", status: 429, now: T0, retryAfterSec: 5 });
    expect(closed.error).toBeNull();
    expect(loginView(closed, T0 + 1000)).toEqual({ view: "blocked", secondsLeft: 4 });
    const open = reduceLogin(closed, { type: "tick", now: T0 + 5000 });
    // тик уменьшает и счётчик повтора (60 → 59), и проверяет часы; главное — вид «код», а не «ошибка»
    expect(loginView(open, T0 + 5000)).toEqual({ view: "code", resendIn: RESEND_SEC - 1 });
  });
});

describe("вход: слова и числа совпадают с формой", () => {
  const form = readFileSync("components/lk/LoginForm.tsx", "utf8");
  // Z4044: форма собрана из общих шагов и этой модели — своих копий слов и чисел в ней быть не должно (раньше тест требовал слова ошибок В форме).
  it("слова ошибок живут только в модели: форма и шаги их не копируют, шаги читают через `loginView`", () => {
    for (const text of Object.values(LOGIN_ERRORS)) {
      expect(form, `в LoginForm.tsx своя копия «${text}»`).not.toContain(JSON.stringify(text));
      for (const step of ["phone", "code", "bot", "perm"] as const) expect(loginStepSource(step), `в шаге ${step} своя копия «${text}»`).not.toContain(JSON.stringify(text));
    }
    for (const step of ["phone", "code", "bot", "perm"] as const) expect(loginStepSource(step)).toContain("loginView(");
    expect(form).toContain("reduceLogin");
  });
  it("минута повтора и «15 минут» закрытого входа — одни числа в модели и в общем движке; форма своих не держит", () => {
    expect(form).not.toMatch(/const RESEND_SEC\b|const LOCK_FALLBACK_SEC\b/);
    expect(RESEND_SEC).toBe(60);
    expect(LOCK_FALLBACK_SEC).toBe(15 * 60);
    const engine = readFileSync("lib/login/engine.ts", "utf8");
    expect(engine).toContain(`export const LOCK_MINUTES = ${LOCK_FALLBACK_SEC / 60};`);
  });
  it("модуль чистый: без сети, часов и браузера — «сейчас» приходит из события", () => {
    const src = readFileSync("lib/lk/login-state.ts", "utf8");
    expect(src).not.toMatch(/\bfetch\(|Date\.now|setTimeout|setInterval|window\.|document\./);
  });
});
