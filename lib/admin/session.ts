// Сессия раздела «Админ» (макет T-20261223-lk-dizajn, кадр 7).
// Вход — по телефону (Z144, TG 5762: «как в sup2, никаких ключей»): форма `/admin/vhod` → `/admin/enter` проверяет код (`lib/admin/login.ts`:
// телефон из `ADMIN_PHONES`, код из бота или постоянный из `ADMIN_CODES`) и ставит cookie; уводит на «Партнёры». Ключа владельца во входе нет,
// `TRIAL_OWN_KEY` остаётся только основой подписи cookie и кодов (`codeKey`). Ссылка `/admin/enter?o=…` ничего не читает (дыра 3, Z130).
// Cookie — подписанный срок (`<до когда, мс>.<hmac>`), подпись на производном ключе; ключ в cookie не лежит. В базе лежат только ОТОЗВАННЫЕ входы («Выйти», `admin_revoked_sessions`).
// Нет ключа на сервере (< 32 знаков) — пропуска нет ни у кого.

import { createHmac } from "node:crypto";
import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { derive } from "@/lib/secret-derive";
import { safeEqual } from "@/lib/safe-equal";

export const ADMIN_COOKIE = "lk_admin";
/** Сколько живёт вход: 2 часа (было 12; дыра 9, Z130), дальше — снова по ключу на /admin/vhod. «Выйти» отзывает вход сразу (`admin_revoked_sessions`). */
export const ADMIN_TTL_MS = 2 * 60 * 60 * 1000;

/** Ключ подписи cookie «Админ»: производный от ключа владельца с меткой `admin-session` (`lib/secret-derive.ts`); нет ключа на сервере — null. */
const secret = (env: NodeJS.ProcessEnv): string | null => derive("admin-session", env);

const mac = (until: string, key: string): string => createHmac("sha256", key).update(`lk-admin|${until}`).digest("hex");

/** Строка `Set-Cookie` входа в «Админ» (одна для /admin/enter и для входа администратора со страницы партнёра). */
export const adminSetCookie = (token: string): string =>
  `${ADMIN_COOKIE}=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${Math.floor(ADMIN_TTL_MS / 1000)}${process.env.NODE_ENV === "production" ? "; Secure" : ""}`;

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

/** Подпись cookie (она же номер входа в списке отозванных); null — cookie не настоящая. */
const macOf = (token: string | null | undefined): string | null => /^\d{10,16}\.([0-9a-f]{64})$/.exec(token ?? "")?.[1] ?? null;

/** Отозван ли вход (после «Выйти»). Сбой базы — как отозван: лучше не пустить, чем пустить вышедшего. */
export type RevokedCheck = (mac: string) => Promise<boolean>;
const revokedInDb: RevokedCheck = async (mac) => {
  const [r] = await rows<{ x: number }>(sql`select 1 as x from admin_revoked_sessions where mac = ${mac}`);
  return !!r;
};

/** Вход настоящий, не просрочен И не отозван «Выйти». Для страниц и ручек «Админ» (вместо голой подписи `verifyAdminToken`). */
export async function adminTokenLive(token: string | null | undefined, now: number, env: NodeJS.ProcessEnv = process.env, revoked: RevokedCheck = revokedInDb): Promise<boolean> {
  if (!verifyAdminToken(token, now, env)) return false;
  try {
    return !(await revoked(macOf(token)!));
  } catch {
    return false;
  }
}

/** «Выйти»: отозвать вход — прежняя cookie больше не пройдёт, даже если её кто-то успел скопировать. Чужую и просроченную не записываем. */
export async function revokeAdminToken(token: string | null | undefined, now: number, env: NodeJS.ProcessEnv = process.env): Promise<boolean> {
  if (!verifyAdminToken(token, now, env)) return false;
  const until = Number(token!.split(".")[0]);
  await rows(sql`delete from admin_revoked_sessions where until_ms < ${now}`);
  await rows(sql`insert into admin_revoked_sessions (mac, until_ms) values (${macOf(token)!}, ${until}) on conflict (mac) do nothing returning 1`);
  return true;
}

/** Запрос от владельца, вошедшего в «Админ» (для ручек `/api/admin/*`): подпись верна, срок не вышел, вход не отозван. */
export const isAdminRequest = (req: Request, now = Date.now(), env: NodeJS.ProcessEnv = process.env, revoked: RevokedCheck = revokedInDb): Promise<boolean> =>
  adminTokenLive(adminCookieFromHeader(req.headers.get("cookie")), now, env, revoked);
