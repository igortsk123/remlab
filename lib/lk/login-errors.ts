// Четыре понятных ошибки входа в кабинет + «не ушёл код при повторной отправке» (Z3421, вход как в sup2, шаг 3; образец — verify/page.tsx sup2, ErrorState).
// Модуль чистый: из ответа сервера (`/api/lk/login`, `/api/lk/login/verify`) получает ВИД ошибки и по виду — готовую строку на русском или английском.
// Действующее поведение входа не меняется: экран `LoginForm` пока читает свои строки, этот модуль — единый словарь для следующего шага.
//
// Приватность (дыра 5, Z130): сервер намеренно отвечает одинаково на «нет такого телефона» и «неверный код» (401 `bad`) — поэтому `bad` = wrong_code, а не no_access.
// no_access даётся ТОЛЬКО когда сервер сам явно назвал причину (`error: "no_access"`); сейчас он так не отвечает нигде, и ни один действующий код ответа в no_access не превращается.

export type LoginErrorKind = "wrong_code" | "expired" | "rate_limit" | "no_access" | "resend_failed";
export type LoginLang = "ru" | "en";
export type LoginEndpoint = "login" | "verify";

export const LOGIN_ERROR_KINDS: readonly LoginErrorKind[] = ["wrong_code", "expired", "rate_limit", "no_access", "resend_failed"];

export const LOGIN_ERROR_TEXT: Record<LoginLang, Record<LoginErrorKind, string>> = {
  ru: {
    wrong_code: "Неверный код",
    expired: "Срок действия кода истёк",
    rate_limit: "Слишком много попыток, попробуйте позже",
    no_access: "Нет доступа: этого номера нет среди сотрудников",
    resend_failed: "Не удалось отправить код ещё раз. Попробуйте позже",
  },
  en: {
    wrong_code: "Wrong code",
    expired: "The code has expired",
    rate_limit: "Too many attempts, please try again later",
    no_access: "No access: this number is not among the staff",
    resend_failed: "Could not send the code again. Please try later",
  },
};

/** Строка ошибки для экрана; язык по умолчанию — русский. */
export function loginErrorText(kind: LoginErrorKind, lang: LoginLang = "ru"): string {
  return LOGIN_ERROR_TEXT[lang][kind];
}

/**
 * Ответ сервера → вид ошибки. `status` — HTTP-код, `json` — тело ответа (поле `error`).
 * null — не одна из пяти (успех 200, «не телефон» 400, чужой Origin 403, прочий сбой сервера на проверке кода): экран оставляет свою прежнюю строку.
 *
 * verify: 401 `bad` → wrong_code; `expired` → expired; 429 (`locked`, `rate`) → rate_limit; `no_access` → no_access.
 * login (запрос и повторная отправка кода): 429 → rate_limit; 5xx → resend_failed; `no_access` → no_access.
 */
export function loginErrorKind(endpoint: LoginEndpoint, status: number, json: unknown): LoginErrorKind | null {
  if (status >= 200 && status < 300) return null;
  const code = json && typeof json === "object" && typeof (json as { error?: unknown }).error === "string" ? (json as { error: string }).error : "";
  if (status === 429) return "rate_limit";
  if (code === "no_access") return "no_access";
  if (endpoint === "verify") {
    if (code === "expired") return "expired";
    if (code === "bad" && status === 401) return "wrong_code";      // 400 `bad` — не тот вид запроса (нет kind), а не неверный код
    return null;
  }
  if (status >= 500) return "resend_failed";
  return null;
}
