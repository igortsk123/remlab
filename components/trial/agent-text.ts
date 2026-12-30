// Z177 · зона Г: тексты экрана /try для вошедшего в кабинет (при TRY_LOGIN=1). Два языка, как у остального /try. Простыми словами: что случилось и что делать.
// Коды — ответы `POST /api/trial` за входом (`app/api/trial/route.ts`, uploadWithLogin). Каждый код ручки — своя фраза (Z177-n44): раньше
// company_stopped, rate, too_many_uploads, ref_conflict, not_migrated, internal падали в общую «проверьте связь». Страж — `tests/unit/z177-n44-try-kody.test.ts`
// (берёт коды из исходника ручки и приёма; новый код без фразы — красный). Общие коды файла (тип, размер, HEIC, битый файл) — `lib/trial/steps.ts:uploadErrorText`.
import { ruPlural, type TrialLang } from "@/lib/trial/i18n";
import { uploadErrorText } from "@/lib/trial/steps";

type Pair = { ru: string; en: string };
const pick = (p: Pair, lang: TrialLang): string => p[lang];

export const AGENT_GATE = {
  loginTitle: { ru: "Войдите в кабинет", en: "Sign in to your account" },
  loginText: {
    ru: "Чтобы построить 3D, войдите в кабинет компании. Тогда планировка попадёт в ваш список заданий, а ссылку на тур вы получите от нас.",
    en: "Sign in to your company account to build a 3D tour. The plan then appears in your list of jobs.",
  },
  loginButton: { ru: "Войти в кабинет", en: "Sign in" },
  limitTitle: { ru: "Пакет планировок закончился", en: "The plan package has run out" },
  limitAdminText: {
    ru: "Новые планировки не принимаются, пока не пополнен лимит. Пополните лимит в кабинете — раздел «Лимит». Готовые туры работают как раньше.",
    en: "New plans are not accepted until the limit is topped up. Top it up in your account, in the Limit section. Finished tours keep working.",
  },
  limitOtherText: {
    ru: "Новые планировки не принимаются, пока не пополнен лимит. Обратитесь к администратору компании: он пополнит лимит. Готовые туры работают как раньше.",
    en: "New plans are not accepted until the limit is topped up. Please ask your company administrator to top it up. Finished tours keep working.",
  },
  limitButton: { ru: "Открыть «Лимит»", en: "Open Limit" },
  noRightTitle: { ru: "Нет права создавать задания", en: "You can't create jobs" },
  noRightText: { ru: "Вашей учётной записи не разрешено строить 3D. Обратитесь к администратору компании.", en: "Your account isn't allowed to build tours. Please ask your company administrator." },
  // вошёл, но компания остановлена (Z177-n44): раньше экран писал «Войдите в кабинет» — сессия без readStopped остановленную компанию не видит
  stoppedTitle: { ru: "Доступ компании остановлен", en: "Your company's access is stopped" },
  stoppedText: { ru: "Доступ вашей компании остановлен — обратитесь к администратору.", en: "Your company's access has been stopped. Please contact your administrator." },
} as const satisfies Record<string, Pair>;

export const AGENT_UPLOAD_ERRORS: Record<string, Pair> = {
  login_required: { ru: "Сеанс закончился. Войдите в кабинет и загрузите план ещё раз.", en: "Your session has ended. Sign in and upload the plan again." },
  limit_exhausted: { ru: "Генерации закончились. Обратитесь к администратору компании.", en: "No generations left. Please contact your company administrator." },
  forbidden_perm: { ru: AGENT_GATE.noRightText.ru, en: AGENT_GATE.noRightText.en },
  // ручка шлёт company_stopped (до n44 здесь был ключ stopped, и агент остановленной компании видел «проверьте связь»)
  company_stopped: { ru: AGENT_GATE.stoppedText.ru, en: AGENT_GATE.stoppedText.en },
  rate: { ru: "Слишком много загрузок подряд — подождите минуту.", en: "Too many uploads in a row. Please wait a minute." },
  too_many_uploads: { ru: "Уже идут другие загрузки вашей компании — подождите несколько секунд и повторите.", en: "Other uploads from your company are still in progress. Please wait a few seconds and try again." },
  ref_conflict: { ru: "Номер этой загрузки уже занят другим файлом. Загрузите план ещё раз.", en: "This upload number is already used for another file. Please upload the plan again." },
  queue_full: { ru: "Сейчас много заданий. Попробуйте через несколько минут.", en: "There are many jobs right now. Please try again in a few minutes." },
  busy: { ru: "Сервис занят. Попробуйте через несколько минут.", en: "The service is busy. Please try again in a few minutes." },
  keys_not_configured: { ru: "Сервис временно недоступен. Попробуйте позже.", en: "The service is temporarily unavailable. Please try again later." },
  not_migrated: { ru: "Сервис временно недоступен. Попробуйте позже.", en: "The service is temporarily unavailable. Please try again later." },
};

// «подряд» за входом — окно компании `TRY_RATE` (до 10 мин): сколько ждать — из Retry-After ответа 429; нет заголовка — «минуту»
function rateText(lang: TrialLang, retryAfterSec?: number | null): string {
  const m = retryAfterSec && retryAfterSec > 0 ? Math.max(1, Math.ceil(retryAfterSec / 60)) : 1;
  if (m === 1) return AGENT_UPLOAD_ERRORS.rate![lang];
  return lang === "ru" ? `Слишком много загрузок подряд — подождите ${m} ${ruPlural(m, "минуту", "минуты", "минут")}.` : `Too many uploads in a row. Please wait ${m} minutes.`;
}

/** Текст ошибки загрузки вошедшего агента; null — кода нет в списке (форма берёт обычный текст /try). */
export const agentUploadError = (code: string | undefined, lang: TrialLang, retryAfterSec?: number | null): string | null =>
  code === "rate" ? rateText(lang, retryAfterSec) : code && Object.hasOwn(AGENT_UPLOAD_ERRORS, code) ? pick(AGENT_UPLOAD_ERRORS[code]!, lang) : null;

/** Фраза формы /try для вошедшего: сперва коды входа (выше), потом общие коды файла и сайта (`uploadErrorText`). */
export const signedInUploadError = (code: string | undefined, lang: TrialLang, retryAfterSec?: number | null): string =>
  agentUploadError(code, lang, retryAfterSec) ?? uploadErrorText(code, lang, retryAfterSec);

/** Новый номер отправки формы (`clientRef`, зона В: `[A-Za-z0-9_-]{8,40}`): один на попытку, не на каждый показ формы — повтор клика не создаёт второе задание. */
export function newClientRef(rand: (n: number) => Uint8Array = (n) => crypto.getRandomValues(new Uint8Array(n))): string {
  const abc = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789";
  return Array.from(rand(22), (b) => abc[b % abc.length]).join("");
}
