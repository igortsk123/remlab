// Z177 · зона Г: тексты экрана /try для вошедшего в кабинет (при TRY_LOGIN=1). Два языка, как у остального /try. Простыми словами: что случилось и что делать.
// Коды — ответы `POST /api/trial` зоны В (kontrakt-v § 4): 401 login_required, 402 limit_exhausted, 403 forbidden_perm, 429 queue_full, 503 busy | keys_not_configured.
import type { TrialLang } from "@/lib/trial/i18n";

type Pair = { ru: string; en: string };
const pick = (p: Pair, lang: TrialLang): string => p[lang];

export const AGENT_GATE = {
  loginTitle: { ru: "Войдите в кабинет", en: "Sign in to your account" },
  loginText: {
    ru: "Чтобы построить 3D, войдите в кабинет компании. Тогда планировка попадёт в ваш список заданий, а ссылку на тур вы получите от нас.",
    en: "Sign in to your company account to build a 3D tour. The plan then appears in your list of jobs.",
  },
  loginButton: { ru: "Войти в кабинет", en: "Sign in" },
  noRightTitle: { ru: "Нет права создавать задания", en: "You can't create jobs" },
  noRightText: { ru: "Вашей учётной записи не разрешено строить 3D. Обратитесь к администратору компании.", en: "Your account isn't allowed to build tours. Please ask your company administrator." },
} as const satisfies Record<string, Pair>;

export const AGENT_UPLOAD_ERRORS: Record<string, Pair> = {
  login_required: { ru: "Сеанс закончился. Войдите в кабинет и загрузите план ещё раз.", en: "Your session has ended. Sign in and upload the plan again." },
  limit_exhausted: { ru: "Генерации закончились. Обратитесь к администратору компании.", en: "No generations left. Please contact your company administrator." },
  forbidden_perm: { ru: AGENT_GATE.noRightText.ru, en: AGENT_GATE.noRightText.en },
  stopped: { ru: "Работа компании приостановлена. Обратитесь к администратору.", en: "Your company's access is paused. Please contact your administrator." },
  queue_full: { ru: "Сейчас много заданий. Попробуйте через несколько минут.", en: "There are many jobs right now. Please try again in a few minutes." },
  busy: { ru: "Сервис занят. Попробуйте через несколько минут.", en: "The service is busy. Please try again in a few minutes." },
  keys_not_configured: { ru: "Сервис временно недоступен. Попробуйте позже.", en: "The service is temporarily unavailable. Please try again later." },
};

/** Текст ошибки загрузки вошедшего агента; null — кода нет в списке (форма берёт обычный текст /try). */
export const agentUploadError = (code: string | undefined, lang: TrialLang): string | null =>
  code && Object.hasOwn(AGENT_UPLOAD_ERRORS, code) ? pick(AGENT_UPLOAD_ERRORS[code]!, lang) : null;

/** Новый номер отправки формы (`clientRef`, зона В: `[A-Za-z0-9_-]{8,40}`): один на попытку, не на каждый показ формы — повтор клика не создаёт второе задание. */
export function newClientRef(rand: (n: number) => Uint8Array = (n) => crypto.getRandomValues(new Uint8Array(n))): string {
  const abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
  return Array.from(rand(22), (b) => abc[b % abc.length]).join("");
}
