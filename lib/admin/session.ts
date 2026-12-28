// Сессия раздела «Админ» (макет T-20261223-lk-dizajn, кадр 7).
// Вход — по телефону (Z144, TG 5762: «как в sup2, никаких ключей»): форма `/admin/vhod` → `/admin/enter` проверяет код (`lib/admin/login.ts`:
// телефон из `ADMIN_PHONES`, код из бота или постоянный из `ADMIN_CODES`) и ставит cookie; уводит на «Партнёры». Ключа владельца во входе нет,
// `TRIAL_OWN_KEY` остаётся только основой подписи cookie и кодов (`codeKey`). Ссылка `/admin/enter?o=…` ничего не читает (дыра 3, Z130).
// Cookie — подписанный срок и «кто вошёл» (`<до когда, мс>.<маска телефона, base64url>.<hmac>`; прежний вид без середины ещё принимается, пока такие входы не истекли — ≤2 ч),
// подпись на производном ключе; ключ и полный номер в cookie не лежат — маску пишет в `admin_audit_log.actor` каждая правка денег и доступа (Z130). В базе лежат только ОТОЗВАННЫЕ входы («Выйти», `admin_revoked_sessions`).
// Нет ключа на сервере (< 32 знаков) — пропуска нет ни у кого.

import { createHmac } from "node:crypto";
import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { maskPhone } from "@/lib/lk/phone";
import { derive } from "@/lib/secret-derive";
import { safeEqual } from "@/lib/safe-equal";

export const ADMIN_COOKIE = "lk_admin";
/** Сколько живёт вход: 2 часа (было 12; дыра 9, Z130), дальше — снова по ключу на /admin/vhod. «Выйти» отзывает вход сразу (`admin_revoked_sessions`). */
export const ADMIN_TTL_MS = 2 * 60 * 60 * 1000;

/** Ключ подписи cookie «Админ»: производный от ключа владельца с меткой `admin-session` (`lib/secret-derive.ts`); нет ключа на сервере — null. */
const secret = (env: NodeJS.ProcessEnv): string | null => derive("admin-session", env);

/** Подпись входа. С `who` (маска телефона, Z130-деньги) — в подпись входит и она, подделать «кто вошёл» нельзя; без неё — прежний вид (cookie, выданные до этой правки, живут до 2 часов). */
const mac = (until: string, key: string, who?: string): string => createHmac("sha256", key).update(who ? `lk-admin|${until}|${who}` : `lk-admin|${until}`).digest("hex");

/** Cookie: `<до когда>.<кто>.<подпись>` (кто — маска телефона в base64url) или прежний `<до когда>.<подпись>`. */
const TOKEN_RE = /^(\d{10,16})\.(?:([A-Za-z0-9_-]{4,64})\.)?([0-9a-f]{64})$/;

/** Что писать в журнал, когда вошёл не по телефону (cookie выдана до правки) — запись всё равно получает «кто». */
export const ACTOR_UNKNOWN = "вход без телефона (старая cookie)";

/** Строка `Set-Cookie` входа в «Админ» (одна для /admin/enter и для входа администратора со страницы партнёра). */
export const adminSetCookie = (token: string): string =>
  `${ADMIN_COOKIE}=${token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${Math.floor(ADMIN_TTL_MS / 1000)}${process.env.NODE_ENV === "production" ? "; Secure" : ""}`;

/** Значение cookie для входа, действующего до `now + ADMIN_TTL_MS`; null — на сервере нет ключа владельца.
 *  `phone` — нормализованный телефон вошедшего: в cookie кладётся только его маска («+7 900 ***-**-67»), по ней журнал `admin_audit_log` пишет «кто сделал». */
export function signAdminToken(now: number, env: NodeJS.ProcessEnv = process.env, phone?: string): string | null {
  const key = secret(env);
  if (!key) return null;
  const until = String(now + ADMIN_TTL_MS);
  if (!phone) return `${until}.${mac(until, key)}`;
  const who = Buffer.from(maskPhone(phone), "utf8").toString("base64url");
  return `${until}.${who}.${mac(until, key, who)}`;
}

/** Cookie настоящая и не просрочена. Чужое, битое, пустое и «без ключа на сервере» — false. */
export function verifyAdminToken(token: string | null | undefined, now: number, env: NodeJS.ProcessEnv = process.env): boolean {
  const key = secret(env);
  if (!key || !token) return false;
  const m = TOKEN_RE.exec(token);
  if (!m) return false;
  if (!safeEqual(m[3]!, mac(m[1]!, key, m[2]))) return false;
  return Number(m[1]) > now;
}

/** Кто вошёл — маска телефона из подписанной cookie; cookie старого вида — `ACTOR_UNKNOWN`; не настоящая — null. */
export function adminActorOf(token: string | null | undefined, now: number, env: NodeJS.ProcessEnv = process.env): string | null {
  if (!verifyAdminToken(token, now, env)) return null;
  const who = TOKEN_RE.exec(token!)![2];
  return who ? Buffer.from(who, "base64url").toString("utf8") : ACTOR_UNKNOWN;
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
const macOf = (token: string | null | undefined): string | null => TOKEN_RE.exec(token ?? "")?.[3] ?? null;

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

/** «Кто сделал» для журнала `admin_audit_log.actor`: маска телефона из cookie запроса (звать после `isAdminRequest`). Нет настоящей cookie — `ACTOR_UNKNOWN`, запись всё равно не безымянная. */
export const adminActorOfRequest = (req: Request, now = Date.now(), env: NodeJS.ProcessEnv = process.env): string =>
  adminActorOf(adminCookieFromHeader(req.headers.get("cookie")), now, env) ?? ACTOR_UNKNOWN;
