// Адрес сайта в документации и примерах кода для партнёра (Z177-n55н) — ОДИН источник.
// Значение — из настройки `NEXT_PUBLIC_PARTNER_SITE_URL` (подставляется при сборке, видно и странице, и браузеру), запасное — основное имя сайта `rem-lab.online`
// (ADR-0571: основной `rem-lab.online`, `remont-lab.online` — зеркало, «позже уберётся»; тот же адрес отдаёт `tourOrigin` в ответах API).
// Адрес API партнёру — `<сайт>/api/partner/v1` (ручка открыта на обоих именах сайта, `caddy/Caddyfile.rem-lab`).
// НЕ путать с адресом ссылки на тур в ответе API: его собирает `lib/http/origin.ts` (`tourOrigin`), здесь он не участвует.

export const SITE_FALLBACK = "https://rem-lab.online";
export const API_PATH = "/api/partner/v1";

/** Адрес сайта без «/» на конце; пустая или нечитаемая настройка → запасной. */
export function siteUrl(env: string | undefined = process.env.NEXT_PUBLIC_PARTNER_SITE_URL): string {
  const v = (env ?? "").trim().replace(/\/+$/, "");
  return /^https?:\/\/[a-z0-9.-]+(:\d+)?$/i.test(v) ? v : SITE_FALLBACK;
}

export const SITE_URL = siteUrl();
export const SITE_HOST = SITE_URL.replace(/^https?:\/\//, "");
export const API_BASE = SITE_URL + API_PATH;
