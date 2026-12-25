// Кто вошёл в кабинет партнёра: cookie → сотрудник → партнёр из базы. Сотрудник выключен или партнёр остановлен/удалён — как не вошёл
// (остановленный не работает и в API; в кабинете ему открыто только чтение готового — Z134). Каждый запрос сверяется с базой: остановили — кабинет закрылся сразу, не через 12 часов.

import { sql } from "drizzle-orm";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { LK_COOKIE, lkCookieFromHeader, verifyLkToken } from "@/lib/lk/session";
import { rows } from "@/lib/trial/sql";

export type LkRole = "admin" | "accountant";
/** `stopped` — работа с партнёром остановлена: кабинет открыт ТОЛЬКО для чтения готового (читающие ручки и страницы просят `readStopped`; остальные его не видят). */
export type LkPartner = { id: string; name: string; staffId: number; role: LkRole; stopped: boolean };

async function activeStaff(staffId: number | null, readStopped = false): Promise<LkPartner | null> {
  if (!staffId) return null;
  const [r] = await rows<{ id: string; name: string; staff_id: string; role: LkRole; stopped: boolean }>(sql`
    select p.id, p.name, s.id as staff_id, s.role, p.stopped from partner_staff s join partners p on p.id = s.partner_id
    where s.id = ${staffId} and s.active and (${readStopped} or not p.stopped) limit 1`);
  return r ? { id: r.id, name: r.name, staffId: Number(r.staff_id), role: r.role, stopped: r.stopped } : null;
}

/** Для серверных страниц: вошедший партнёр или null. */
export async function partnerSession(readStopped = false): Promise<LkPartner | null> {
  const jar = await cookies();
  return activeStaff(verifyLkToken(jar.get(LK_COOKIE)?.value, Date.now()), readStopped);
}

/** Для ручек `/api/lk/*`: вошедший партнёр по cookie запроса или null. */
export async function partnerOfRequest(req: Request, now = Date.now(), readStopped = false): Promise<LkPartner | null> {
  return activeStaff(verifyLkToken(lkCookieFromHeader(req.headers.get("cookie")), now), readStopped);
}

/** Для страниц кабинета: не вошёл — на вход. */
export async function requirePartner(readStopped = false): Promise<LkPartner> {
  const p = await partnerSession(readStopped);
  if (!p) redirect("/lk/vhod");
  return p;
}

/** Страницы с действиями (лимит, ключи, сотрудники): остановленного партнёра отправляем туда, где можно смотреть готовое. */
export async function requireActivePartner(): Promise<LkPartner> {
  const p = await requirePartner(true);
  if (p.stopped) redirect(LK_READONLY_HOME);
  return p;
}
/** Куда попадает вошедший: действующий — на «Лимит», остановленный — на «Задания» (там готовое и чертежи). */
export const LK_READONLY_HOME = "/lk/zadaniya";
export const lkHome = (p: Pick<LkPartner, "stopped">): string => (p.stopped ? LK_READONLY_HOME : "/lk/limit");
