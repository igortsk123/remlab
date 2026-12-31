// Состояния формы входа по телефону (О3 · 031 плана Астры): чистая функция, без сети и таймеров, чтобы шаги телефона и кода
// (033, 034) и «Вход в Админ» брали одни и те же правила. Смысл — как в `components/lk/LoginForm.tsx` и макете «Вход» (12 кадров).
// Шесть видов экрана: телефон · ожидание · код · повтор · ошибка · блокировка; ещё два шага формы — «бот» и «постоянный код».

import { normalizePhone } from "@/lib/lk/phone";

/** Как на сервере: код в бота — не чаще раза в минуту (`TG_RESEND_SEC`). */
export const RESEND_SEC = 60;
/** Закрытый вход без срока в ответе: «5 подряд» закрывают на 15 минут, прочий 429 — на минуту (как в форме). */
export const LOCK_FALLBACK_SEC = 15 * 60;
export const TOO_MANY_FALLBACK_SEC = 60;

export type LoginStep = "phone" | "code" | "bot" | "perm";
/** Способ входа: код из Телеграма или постоянный код. */
export type LoginWay = "tg" | "perm";
/** Какой запрос в пути: запрос кода или проверка кода. */
export type LoginRequest = "request" | "check";
export type LoginErrorKey = "emptyPhone" | "badPhone" | "emptyCode" | "badCode" | "wrong" | "wrongTg" | "server";

/** Тексты ошибок поля — те же слова, что в форме (правка слов — здесь, не в экране). Экран не выдаёт, подключён ли телефон. */
export const LOGIN_ERRORS: Record<LoginErrorKey, string> = {
  emptyPhone: "Введите номер телефона.",
  badPhone: "Проверьте номер: он должен быть вида +7 900 123-45-67.",
  emptyCode: "Введите 6 цифр кода.",
  badCode: "Код — это 6 цифр.",
  wrong: "Неверный телефон или код. Проверьте и попробуйте ещё раз.",
  wrongTg: "Неверный код. Проверьте код из бота или введите постоянный код.",
  server: "Не получилось. Попробуйте ещё раз.",
};

export interface LoginState {
  /** Какой шаг формы под всем остальным. */
  step: LoginStep;
  /** Запрос ушёл, ответа нет (кнопка неактивна). */
  waiting: boolean;
  /** Ошибка поля; закрытый вход ошибкой поля не считается — см. `blockedUntil`. */
  error: LoginErrorKey | null;
  /** Сколько секунд до повторной отправки кода (только шаг «код»). */
  resendIn: number;
  /** Метка времени (мс), до которой вход закрыт; `null` — открыт. */
  blockedUntil: number | null;
}

export const initialLoginState: LoginState = { step: "phone", waiting: false, error: null, resendIn: 0, blockedUntil: null };

export type LoginEvent =
  | { type: "submit-phone"; phoneText: string; now: number }
  | { type: "submit-code"; code: string; now: number }
  /** Ответ сервера на запрос кода: «ушёл» / «нужен бот» / «бота нет — постоянный код». */
  | { type: "code-sent" }
  | { type: "need-bot" }
  | { type: "bot-off" }
  | { type: "resend"; now: number }
  /**
   * Ответ сервера не 200. `retryAfterSec` и `locked` — поля ответа; `way` — каким способом вводили код (для текста 401).
   * `during` — какой запрос был в пути: `request` — запрос кода (кнопка на шаге телефона и «повторить» на шаге кода: в форме это одна функция `requestCode`),
   * `check` — проверка введённого кода (шаг кода и шаг постоянного кода). Без `during` 400 читается как общий сбой.
   */
  | { type: "failed"; status: number; now: number; retryAfterSec?: number; locked?: boolean; way?: LoginWay | null; during?: LoginRequest }
  | { type: "network-error" }
  /** Прошла секунда (повтор) или проверка часов (блокировка). */
  | { type: "tick"; now: number }
  | { type: "go"; step: LoginStep };

const isBlocked = (s: LoginState, now: number) => s.blockedUntil !== null && now < s.blockedUntil;

/** Одно правило на все шаги: пока вход закрыт, запросы не уходят и ошибок поля нет. */
export function reduceLogin(s: LoginState, e: LoginEvent): LoginState {
  switch (e.type) {
    case "submit-phone": {
      if (s.waiting || isBlocked(s, e.now)) return s;
      if (e.phoneText.trim() === "") return { ...s, error: "emptyPhone" };
      if (!normalizePhone(e.phoneText)) return { ...s, error: "badPhone" };
      return { ...s, waiting: true, error: null };
    }
    case "submit-code": {
      if (s.waiting || isBlocked(s, e.now)) return s;
      const c = e.code.trim();
      if (c === "") return { ...s, error: "emptyCode" };
      if (!/^\d{6}$/.test(c)) return { ...s, error: "badCode" };
      return { ...s, waiting: true, error: null };
    }
    case "code-sent":
      return { ...s, step: "code", waiting: false, error: null, resendIn: RESEND_SEC };
    case "need-bot":
      return { ...s, step: "bot", waiting: false, error: null, resendIn: 0 };
    case "bot-off":
      return { ...s, step: "perm", waiting: false, error: null, resendIn: 0 };
    case "resend": {
      // повтор — только на шаге кода и только когда минута прошла
      if (s.step !== "code" || s.resendIn > 0 || s.waiting || isBlocked(s, e.now)) return s;
      return { ...s, waiting: true, error: null };
    }
    case "failed": {
      if (e.status === 429) {
        const sec = Math.max(1, Number(e.retryAfterSec) || (e.locked ? LOCK_FALLBACK_SEC : TOO_MANY_FALLBACK_SEC));
        return { ...s, waiting: false, error: null, blockedUntil: e.now + sec * 1000 };
      }
      // 400 «плохой телефон» бывает только у запроса кода (как в форме: `status === 400` → badPhone в `requestCode`); у проверки кода 400 — общий сбой.
      if (e.status === 400) return { ...s, waiting: false, error: e.during === "request" ? "badPhone" : "server" };
      if (e.status === 401) return { ...s, waiting: false, error: e.way === "tg" ? "wrongTg" : "wrong" };
      return { ...s, waiting: false, error: "server" };
    }
    case "network-error":
      return { ...s, waiting: false, error: "server" };
    case "tick": {
      let n = s;
      if (n.resendIn > 0) n = { ...n, resendIn: n.resendIn - 1 };
      if (n.blockedUntil !== null && e.now >= n.blockedUntil) n = { ...n, blockedUntil: null };
      return n;
    }
    case "go":
      return { ...s, step: e.step, error: null, resendIn: e.step === "code" ? s.resendIn : 0 };
  }
}

export type LoginView =
  | { view: "phone" }
  | { view: "waiting"; step: LoginStep }
  | { view: "code"; resendIn: number }
  | { view: "resend" }
  | { view: "error"; step: LoginStep; error: LoginErrorKey; message: string }
  | { view: "blocked"; secondsLeft: number }
  | { view: "bot" }
  | { view: "perm" };

/** Что рисовать сейчас. Порядок важен: закрытый вход перекрывает всё, затем ожидание, затем ошибка. */
export function loginView(s: LoginState, now: number): LoginView {
  if (isBlocked(s, now)) return { view: "blocked", secondsLeft: Math.max(1, Math.ceil((s.blockedUntil! - now) / 1000)) };
  if (s.waiting) return { view: "waiting", step: s.step };
  if (s.error) return { view: "error", step: s.step, error: s.error, message: LOGIN_ERRORS[s.error] };
  if (s.step === "code") return s.resendIn > 0 ? { view: "code", resendIn: s.resendIn } : { view: "resend" };
  return { view: s.step };
}
