// Устаревшая страница после выкладки (Z3492, обзор sup2 строка 13): вкладка кабинета осталась открытой со старой сборкой и шлёт действие сервера,
// которого в новой сборке нет. Next отвечает 404 с заголовком `x-nextjs-action-not-found`. Что делаем: один раз сами обновляем вкладку,
// повтор не раньше чем через 60 секунд (если и новая страница не помогла — это уже не «устарела», обычная обработка ошибки).
// Всё здесь — чистые функции без браузера (время и хранилище приходят снаружи), поэтому проверяются тестом без окна; подключение — `components/lk/StaleReload.tsx`.

export const STALE_HEADER = "x-nextjs-action-not-found";
/** Ключ в sessionStorage вкладки: время последней автоматической перезагрузки (мс от 1970, строкой). */
export const STALE_KEY = "lk-stale-reload";
/** Раньше этого срока после прошлой автоматической перезагрузки новой нет (защита от цикла). */
export const STALE_GAP_MS = 60_000;

/** Тексты: отдельно от «Нет связи» (`err.network` консоли проверки) — человеку важно понимать, что это не обрыв интернета, а новая версия. */
export const STALE_TEXT = {
  ru: "Вышла новая версия кабинета, страница обновится",
  en: "A new version of the cabinet has been released, the page will refresh",
} as const;

/** Ответ сервера «такого действия в этой сборке нет»: 404 и заголовок `x-nextjs-action-not-found` (любое значение — Next ставит «1»). */
export function isStaleAction(res: { status: number; headers: { get(name: string): string | null } }): boolean {
  return res.status === 404 && res.headers.get(STALE_HEADER) !== null;
}

/** Время последней перезагрузки из хранилища: число мс больше нуля, иначе null (пусто, не число, ноль, минус, бесконечность, повреждённое). */
export function parseLast(raw: unknown): number | null {
  if (raw === null || raw === undefined) return null;
  const t = typeof raw === "number" ? raw : typeof raw === "string" && raw.trim() !== "" ? Number(raw) : NaN;
  return Number.isFinite(t) && t > 0 ? t : null;
}

/** Можно ли перезагрузить вкладку сейчас. Раньше не перезагружали (или запись не читается) — да; прошло меньше 60 секунд — нет;
 *  запись «из будущего» (часы переведены назад) — да: после перезагрузки в хранилище ляжет настоящее время, и защита снова работает. */
export function mayReload(now: number, lastReloadAt: number | string | null | undefined): boolean {
  const last = parseLast(lastReloadAt);
  if (last === null) return true;
  if (now < last) return true;
  return now - last >= STALE_GAP_MS;
}

/** Минимум от хранилища вкладки (`sessionStorage`). */
export type StaleStore = { getItem(key: string): string | null; setItem(key: string, value: string): void };

/** Решение и запись одним шагом: можно — записали время и вернули «да» (вызывающий перезагружает), нельзя — «нет».
 *  Хранилище недоступно (приватный режим, отключено) — «нет»: без защиты от цикла не перезагружаем. */
export function claimReload(store: StaleStore, now: number): boolean {
  try {
    if (!mayReload(now, store.getItem(STALE_KEY))) return false;
    store.setItem(STALE_KEY, String(now));
    return true;
  } catch {
    return false;
  }
}
