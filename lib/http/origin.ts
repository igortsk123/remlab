// Чужой сайт не должен писать в наши ручки из браузера посетителя (план b2b-07 п.3, разбор Codex 14.10):
// `frame-ancestors` разрешает только ПОКАЗ рамкой, а POST из чужого источника — отдельный вопрос. Страница демо, 3D и
// рамка встраивания живут на нашем источнике, поэтому Origin у их запросов — наш. Нет Origin (сервер, curl) — пропускаем.

/** Основное имя сайта (`caddy/Caddyfile.rem-lab`): `rem-lab.online`; `remont-lab.online` — зеркало (301 на основное). Адрес по умолчанию для ссылок наружу. */
export const SITE_ORIGIN = "https://rem-lab.online";
const OWN_HOST = /^([a-z0-9-]+\.)*remont-lab\.online$/i;
const LOCAL_HOST = /^(localhost|127\.0\.0\.1)(:\d+)?$/i;

/** Внешний адрес сайта для абсолютных ссылок, которые человек откроет в браузере (T-20261113-10). За прокси `req.url` —
 *  внутренний адрес (https://0.0.0.0:3000), поэтому: переменная окружения (`envBase` места вызова, затем APP_URL), иначе хост из
 *  заголовков прокси — только свой домен (remont-lab.online и поддомены, всегда https; вне production ещё localhost), любой другой
 *  хост (0.0.0.0, подставленный чужой) — адрес сайта. */
export function publicOrigin(req: Request, envBase?: string): string {
  const env = envBase || process.env.APP_URL;
  if (env) return env.replace(/\/$/, "");
  const first = (h: string | null) => (h ?? "").split(",")[0]?.trim() ?? "";
  const host = first(req.headers.get("x-forwarded-host")) || first(req.headers.get("host")) || new URL(req.url).host;
  if (OWN_HOST.test(host)) return `https://${host.toLowerCase()}`;
  if (process.env.NODE_ENV !== "production" && LOCAL_HOST.test(host)) return `http://${host}`;
  return SITE_ORIGIN;
}

/** Адрес для ссылок, которые партнёр отдаёт своему покупателю (`tourUrl` в API): всегда основное имя сайта, не зависит от того, через какое имя пришёл запрос
 *  (`api.rem-lab.online` страниц не отдаёт, зеркало даёт лишний переход 301) и от `APP_URL`. Вне production на localhost — свой адрес (стенд, тесты). */
export function mainOrigin(req: Request): string {
  const first = (h: string | null) => (h ?? "").split(",")[0]?.trim() ?? "";
  const host = first(req.headers.get("x-forwarded-host")) || first(req.headers.get("host")) || new URL(req.url).host;
  if (process.env.NODE_ENV !== "production" && LOCAL_HOST.test(host)) return `http://${host}`;
  return SITE_ORIGIN;
}

/** Боевые имена сайта (основное и зеркало, с поддоменами): для них ссылку тура строит `mainOrigin`, остальное (стенд, разработка) — своё. */
const PROD_HOST = /(^|\.)(rem-lab|remont-lab)\.online$/i;

/** Разбор адреса сайта из окружения: только `http(s)://хост[:порт]` без пути; иначе null (как «не задано»). */
export function parseBase(v: string | undefined): string | null {
  if (!v) return null;
  try {
    const u = new URL(v.trim());
    if (u.protocol !== "http:" && u.protocol !== "https:") return null;
    if (u.pathname !== "/" || u.search || u.hash || u.username || u.password) return null;
    return u.origin;
  } catch {
    return null;
  }
}

/** Адрес для ссылки на ТУР, которую сервер отдаёт наружу (`tourUrl` API, «Скопировать ссылку» в кабинете; Z177, P0 №1: со стенда никаких переходов на прод).
 *  1) `TOUR_PUBLIC_BASE_URL`, если задан; 2) `APP_URL`, если его хост НЕ боевой (стенд, разработка); 3) иначе `mainOrigin` — основное имя сайта, как раньше.
 *  Боевой `APP_URL` по-прежнему игнорируется (зеркало дало бы лишний 301). */
export function tourOrigin(req: Request): string {
  const own = parseBase(process.env.TOUR_PUBLIC_BASE_URL);
  if (own) return own;
  const app = parseBase(process.env.APP_URL);
  if (app && !PROD_HOST.test(new URL(app).hostname)) return app;
  return mainOrigin(req);
}

/** Ссылка на тур задания для покупателя: одна и та же в API (`tourUrl`) и в кабинете («Скопировать ссылку покупателя»). */
export const tourPageUrl = (origin: string, id: string): string => `${origin}/try/${id}/tour?quiz=1`;

/** true — запрос пришёл из браузера с ЧУЖОГО источника (Origin есть и его хост не наш). */
export function foreignOrigin(req: Request): boolean {
  const origin = req.headers.get("origin");
  if (!origin) return false;
  const host = req.headers.get("x-forwarded-host") ?? req.headers.get("host") ?? new URL(req.url).host;
  try {
    return new URL(origin).host !== host;
  } catch {
    return true;
  }
}
