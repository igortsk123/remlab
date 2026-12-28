// Вход в кабинет партнёра по телефону (код из бота или постоянный код, `lib/lk/login-code.ts`) → cookie `lk_partner`.
// В cookie — подписанная запись «сотрудник + до когда» (`<id сотрудника>.<до когда, мс>.<hmac>`), подпись на СВОЁМ ключе (производный от
// `TRIAL_OWN_KEY` с меткой `lk-session`, `lib/secret-derive.ts`; у «Админ» ключ другой и префикс другой: cookie владельца партнёру не подойдёт и наоборот). Кто это и что может — каждый раз из базы (`auth.ts`).
// Нет ключа на сервере (< 32 знаков) — пропуска нет ни у кого.

import { createHmac } from "node:crypto";
import { derive } from "@/lib/secret-derive";
import { safeEqual } from "@/lib/safe-equal";

export const LK_COOKIE = "lk_partner";
/** Сколько живёт вход: 12 часов, дальше — снова по коду. */
export const LK_TTL_MS = 12 * 60 * 60 * 1000;

/** Ключ подписи cookie кабинета: производный от ключа владельца с меткой `lk-session` (`lib/secret-derive.ts`); нет ключа на сервере — null. */
const secret = (env: NodeJS.ProcessEnv): string | null => derive("lk-session", env);

const mac = (staffId: string, until: string, key: string): string => createHmac("sha256", key).update(`lk-staff|${staffId}|${until}`).digest("hex");

/** Значение cookie для входа сотрудника, действующего до `now + LK_TTL_MS`; null — на сервере нет ключа или id не годится. */
export function signLkToken(staffId: number, now: number, env: NodeJS.ProcessEnv = process.env): string | null {
  const key = secret(env);
  if (!key || !Number.isSafeInteger(staffId) || staffId < 1) return null;
  const until = String(now + LK_TTL_MS);
  return `${staffId}.${until}.${mac(String(staffId), until, key)}`;
}

/** Сотрудник из cookie, если подпись настоящая и срок не вышел; иначе null (чужое, битое, пустое, «без ключа на сервере»). */
export function verifyLkToken(token: string | null | undefined, now: number, env: NodeJS.ProcessEnv = process.env): number | null {
  const key = secret(env);
  if (!key || !token) return null;
  const m = /^([1-9]\d{0,14})\.(\d{10,16})\.([0-9a-f]{64})$/.exec(token);
  if (!m) return null;
  if (!safeEqual(m[3]!, mac(m[1]!, m[2]!, key))) return null;
  return Number(m[2]) > now ? Number(m[1]) : null;
}

/** То же, что `verifyLkToken`, плюс когда вход открыт (мс): по нему `auth.ts` гасит входы, открытые до отзыва постоянного кода (Z177, `sessions_after`). */
export function verifyLkSession(token: string | null | undefined, now: number, env: NodeJS.ProcessEnv = process.env): { staffId: number; issuedAt: number } | null {
  const staffId = verifyLkToken(token, now, env);
  if (staffId === null) return null;
  return { staffId, issuedAt: Number(token!.split(".")[1]) - LK_TTL_MS };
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
