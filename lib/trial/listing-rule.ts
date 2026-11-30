// Текст к плану на /try обязателен (владелец TG 2725, T-20261130-kommentarij-obyazatelen): «как минимум общая площадь».
// Проверка нарочно тупая — после trim есть хоть один знак; площадь ли это, не разбираем. ОДНО место правила: форма
// (`components/trial/UploadForm.tsx`) и ручка загрузки (`lib/trial/upload.ts` ← `app/api/trial/route.ts`) зовут `listingFilled`,
// код отказа один — `LISTING_REQUIRED`, текст отказа — `lib/trial/steps.ts` (UPLOAD_ERRORS). Модуль без серверных зависимостей.

/** Сколько знаков текста (после trim) нужно, чтобы загрузку пустили. */
export const TRIAL_LISTING_MIN = 1;

/** Код отказа ручки (400) и ключ текста ошибки формы. */
export const LISTING_REQUIRED = "listing_required";

/** Текст к плану есть: после trim не короче `TRIAL_LISTING_MIN`. */
export function listingFilled(text: string | null | undefined): boolean {
  return (text ?? "").trim().length >= TRIAL_LISTING_MIN;
}
