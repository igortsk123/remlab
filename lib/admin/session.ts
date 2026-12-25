// Вход владельца в раздел «Админ» (макет T-20261223-lk-dizajn, кадр 7: «вход по ключу владельца»).
// Ключ — тот же `TRIAL_OWN_KEY`, что у `?o=` (`lib/trial/owner-key.ts`); отдельного пароля и логина нет (правило «без кодов и логинов»).
// Вход — формой `/admin/vhod`: ключ уходит POST-ом в `/admin/enter` (в теле, не в адресе), тот ставит cookie и уводит на «Партнёры».
// Ссылка `/admin/enter?o=…` ключ больше не читает (дыра 3, Z130): из адреса он попадал в историю браузера, пересылки и журналы входов.
// Cookie — подписанный срок (`<до когда, мс>.<hmac>`), подпись на том же ключе; в базе ничего не хранится, ключ в cookie не лежит.
// Нет ключа на сервере (< 32 знаков) — пропуска нет ни у кого.

import { createHmac } from "node:crypto";
import { derive } from "@/lib/secret-derive";
import { safeEqual } from "@/lib/safe-equal";

export const ADMIN_COOKIE = "lk_admin";
/** Сколько живёт вход: 12 часов, дальше — снова по ссылке владельца. */
export const ADMIN_TTL_MS = 12 * 60 * 60 * 1000;

/** Ключ подписи cookie «Админ»: производный от ключа владельца с меткой `admin-session` (`lib/secret-derive.ts`); нет ключа на сервере — null. */
const secret = (env: NodeJS.ProcessEnv): string | null => derive("admin-session", env);

const mac = (until: string, key: string): string => createHmac("sha256", key).update(`lk-admin|${until}`).digest("hex");

/** Значение cookie для входа, действующего до `now + ADMIN_TTL_MS`; null — на сервере нет ключа владельца. */
export function signAdminToken(now: number, env: NodeJS.ProcessEnv = process.env): string | null {
  const key = secret(env);
  if (!key) return null;
  const until = String(now + ADMIN_TTL_MS);
  return `${until}.${mac(until, key)}`;
}

/** Cookie настоящая и не просрочена. Чужое, битое, пустое и «без ключа на сервере» — false. */
export function verifyAdminToken(token: string | null | undefined, now: number, env: NodeJS.ProcessEnv = process.env): boolean {
  const key = secret(env);
  if (!key || !token) return false;
  const m = /^(\d{10,16})\.([0-9a-f]{64})$/.exec(token);
  if (!m) return false;
  if (!safeEqual(m[2]!, mac(m[1]!, key))) return false;
  return Number(m[1]) > now;
}

/** Значение cookie из заголовка `Cookie` запроса. */
export function adminCookieFromHeader(header: string | null): string | null {
  if (!header) return null;
  for (const part of header.split(";")) {
    const i = part.indexOf("=");
    if (i > 0 && part.slice(0, i).trim() === ADMIN_COOKIE) return part.slice(i + 1).trim();
  }
  return null;
}

/** Запрос от владельца, вошедшего в «Админ» (для ручек `/api/admin/*`). */
export const isAdminRequest = (req: Request, now = Date.now(), env: NodeJS.ProcessEnv = process.env): boolean =>
  verifyAdminToken(adminCookieFromHeader(req.headers.get("cookie")), now, env);
