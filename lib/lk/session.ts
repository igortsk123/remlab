// Вход партнёра в кабинет (макет T-20261223-lk-dizajn, кадр 1: «Введите ключ доступа, который вам выдали при подключении»).
// Ключ — тот же `rl_live_…` / `rl_test_…`, что у API (`lib/partner-api/keys.ts`): отдельного пароля и логина нет, письма не нужны.
// После входа ключ нигде не лежит: в cookie — подписанная запись «партнёр + до когда» (`<партнёр>.<до когда, мс>.<hmac>`), подпись на том же
// серверном ключе, что у «Админ» (`TRIAL_OWN_KEY`, другой префикс подписи: cookie владельца партнёру не подойдёт и наоборот). В базе ничего не пишем.
// Нет ключа на сервере (< 32 знаков) — пропуска нет ни у кого.

import { createHmac } from "node:crypto";
import { safeEqual } from "@/lib/safe-equal";

export const LK_COOKIE = "lk_partner";
/** Сколько живёт вход: 12 часов, дальше — снова по ключу. */
export const LK_TTL_MS = 12 * 60 * 60 * 1000;
const MIN_KEY = 32;
const PARTNER_ID = /^[a-z0-9][a-z0-9-]{1,39}$/;

const secret = (env: NodeJS.ProcessEnv): string | null => {
  const k = env.TRIAL_OWN_KEY ?? "";
  return k.length >= MIN_KEY ? k : null;
};

const mac = (partnerId: string, until: string, key: string): string => createHmac("sha256", key).update(`lk-partner|${partnerId}|${until}`).digest("hex");

/** Значение cookie для входа партнёра, действующего до `now + LK_TTL_MS`; null — на сервере нет ключа или id не годится. */
export function signLkToken(partnerId: string, now: number, env: NodeJS.ProcessEnv = process.env): string | null {
  const key = secret(env);
  if (!key || !PARTNER_ID.test(partnerId)) return null;
  const until = String(now + LK_TTL_MS);
  return `${partnerId}.${until}.${mac(partnerId, until, key)}`;
}

/** Партнёр из cookie, если подпись настоящая и срок не вышел; иначе null (чужое, битое, пустое, «без ключа на сервере»). */
export function verifyLkToken(token: string | null | undefined, now: number, env: NodeJS.ProcessEnv = process.env): string | null {
  const key = secret(env);
  if (!key || !token) return null;
  const m = /^([a-z0-9][a-z0-9-]{1,39})\.(\d{10,16})\.([0-9a-f]{64})$/.exec(token);
  if (!m) return null;
  if (!safeEqual(m[3]!, mac(m[1]!, m[2]!, key))) return null;
  return Number(m[2]) > now ? m[1]! : null;
}

/** Значение cookie `lk_partner` из заголовка `Cookie` запроса. */
export function lkCookieFromHeader(header: string | null): string | null {
  if (!header) return null;
  for (const part of header.split(";")) {
    const i = part.indexOf("=");
    if (i > 0 && part.slice(0, i).trim() === LK_COOKIE) return part.slice(i + 1).trim();
  }
  return null;
}

/** Строка `Set-Cookie`: войти (`token`) или выйти (`null`). */
export function lkSetCookie(token: string | null, env: NodeJS.ProcessEnv = process.env): string {
  const secure = env.NODE_ENV === "production" ? "; Secure" : "";
  return `${LK_COOKIE}=${token ?? ""}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${token ? Math.floor(LK_TTL_MS / 1000) : 0}${secure}`;
}
