// Куда вернуть человека после входа в кабинет (`/lk/vhod?next=…`, Z177 зона Б, Б0). Одна проверка на всех:
// страницы входа, ручка `verify` и редиректы зон В и Г («нет входа → /lk/vhod?next=/try»).
// Принимаем только СВОЙ путь сайта из белого списка — чужой адрес, `//host`, `\`, `javascript:`, управляющие знаки и выход за каталог отклоняем.
// Вход «Админ» параметр не читает вовсе: после него всегда `/admin/partners`.

export const NEXT_MAX = 300;

// Куда можно вернуться: редактор и приём `/try…`, страницы кабинета `/lk/…` (кроме самих входа и выхода — петля).
const ALLOWED = [/^\/try(\/|$)/, /^\/lk\/(?!vhod(\/|$)|exit(\/|$))[a-z0-9_-]/];
const BASE = "http://next.invalid";

/** Проверенный путь возврата (путь + строка запроса, без якоря) или `null` — тогда вести «домой». */
export function safeNext(raw: unknown): string | null {
  if (typeof raw !== "string") return null;
  const s = raw.trim();
  if (s === "" || s.length > NEXT_MAX) return null;
  if (!s.startsWith("/") || s.startsWith("//")) return null;
  if (/[\\\u0000-\u001f\u007f]/.test(s)) return null;
  let u: URL;
  try {
    u = new URL(s, BASE);
  } catch {
    return null;
  }
  if (u.origin !== BASE) return null;
  // Путь после нормализации (`/try/../admin` → `/admin`) обязан остаться в белом списке; скрытые обходы — `%2f`, `%5c`, `%2e` — в пути не допускаем.
  if (/%(2f|5c|2e|00)/i.test(u.pathname)) return null;
  if (!ALLOWED.some((re) => re.test(u.pathname))) return null;
  return u.pathname + u.search;
}
