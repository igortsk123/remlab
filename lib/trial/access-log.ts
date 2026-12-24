// Журнал доступа /try для админа (T-20261223-admin-klyuchi, план п. 3; владелец ✅337 — 365 дней): кто загрузил и кто подтвердил планировку —
// IP (как его видит наш вход, `clientIp`), браузер (User-Agent), время, номер задания. Таблица `trial_access_log` (`db/init/070`) живёт дольше
// задания; срок — `TRIAL_ACCESS_LOG_DAYS` (по умолчанию 365), чистит суточная уборка (`lib/trial/retention.ts`).
// ВЫКЛЮЧАТЕЛЬ `TRIAL_ACCESS_LOG=1` (по умолчанию выкл.): IP посетителей не пишем вовсе. Включать — после правки политики конфиденциальности
// (сейчас там: IP — до двух дней в счётчиках лимитов; `lib/legal/texts.ts`) — решение владельца.
// Просмотр ссылки агента админом (`key_view`) пишется всегда: это IP самого админа, не посетителя (план п. 2 «каждый просмотр ключа — в журнал»).

import { sql, type SQL } from "drizzle-orm";
import { clientIp } from "@/lib/ratelimit/http";

type Env = Record<string, string | undefined>;
type Exec = { execute: (q: SQL) => Promise<unknown> };

export type AccessEvent = "upload" | "confirm" | "key_view";
export type Seen = { ip: string; ua: string | null };

export const ACCESS_LOG_DAYS = 365;
export const UA_MAX = 400;

export const accessLogOn = (env: Env = process.env): boolean => env.TRIAL_ACCESS_LOG === "1";

/** Срок журнала в днях: целое ≥ 1 из `TRIAL_ACCESS_LOG_DAYS`, иначе 365. */
export function accessLogDays(env: Env = process.env): number {
  const n = Number(env.TRIAL_ACCESS_LOG_DAYS);
  return Number.isInteger(n) && n >= 1 ? n : ACCESS_LOG_DAYS;
}

/** IP и браузер запроса; браузер — без управляющих знаков, не длиннее 400. */
export function seenOf(h: Headers, env: Env = process.env): Seen {
  const raw = h.get("user-agent");
  const ua = raw === null ? null : raw.replace(/[\u0000-\u001f\u007f]/g, " ").slice(0, UA_MAX);
  return { ip: clientIp(h, env as NodeJS.ProcessEnv), ua: ua || null };
}

/** Посетитель для журнала — только при включённой записи; иначе null (вызывающий ничего не пишет). */
export const visitorSeen = (h: Headers, env: Env = process.env): Seen | null => (accessLogOn(env) ? seenOf(h, env) : null);

export async function logAccess(tx: Exec, jobId: string, event: AccessEvent, seen: Seen): Promise<void> {
  await tx.execute(sql`insert into trial_access_log (job_id, event, ip, user_agent) values (${jobId}, ${event}, ${seen.ip}, ${seen.ua})`);
}
