// Экран «Секрет подписи» (кабинет партнёра): чистые функции без базы — их читает и браузер (тест `tests/unit/lk-partner-keys.test.ts`).

/** Название по умолчанию: ключ без названия экран называет по дате создания, а не этим словом. */
export const KEY_DEFAULT_LABEL = "Ключ сайта";
export const KEY_LABEL_MAX = 60;
export const KEY_MAX = 10;
export const URL_MAX = 500;

/** Название ключа: пусто → «Ключ сайта»; слишком длинное, с переносом или знаками < > — undefined (отказ). */
export function cleanKeyLabel(v: unknown): string | undefined {
  if (v === undefined || v === null) return KEY_DEFAULT_LABEL;
  if (typeof v !== "string") return undefined;
  const t = v.trim().replace(/\s+/g, " ");
  if (!t) return KEY_DEFAULT_LABEL;
  if (t.length > KEY_LABEL_MAX || /[<>\u0000-\u001f]/.test(t)) return undefined;
  return t;
}

/** Адрес для сообщений: пусто — «убрать адрес» (null); не https или слишком длинный — undefined; иначе без пробелов по краям. Полную проверку (закрытые сети) делает сервер. */
export function cleanWebhookUrl(v: unknown): string | null | undefined {
  if (typeof v !== "string") return undefined;
  const t = v.trim();
  if (!t) return null;
  if (t.length > URL_MAX || !/^https:\/\/[^\s]+$/i.test(t)) return undefined;
  return t;
}
