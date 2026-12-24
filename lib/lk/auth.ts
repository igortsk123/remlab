// Кто вошёл в кабинет партнёра: cookie → сотрудник → партнёр из базы. Сотрудник выключен или партнёр остановлен/удалён — как не вошёл
// (остановленный не работает и в API). Каждый запрос сверяется с базой: остановили — кабинет закрылся сразу, не через 12 часов.

import { sql } from "drizzle-orm";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { LK_COOKIE, lkCookieFromHeader, verifyLkToken } from "@/lib/lk/session";
import { rows } from "@/lib/trial/sql";

export type LkRole = "admin" | "accountant";
export type LkPartner = { id: string; name: string; staffId: number; role: LkRole };

async function activeStaff(staffId: number | null): Promise<LkPartner | null> {
  if (!staffId) return null;
  const [r] = await rows<{ id: string; name: string; staff_id: string; role: LkRole }>(sql`
    select p.id, p.name, s.id as staff_id, s.role from partner_staff s join partners p on p.id = s.partner_id
    where s.id = ${staffId} and s.active and not p.stopped limit 1`);
  return r ? { id: r.id, name: r.name, staffId: Number(r.staff_id), role: r.role } : null;
}

/** Для серверных страниц: вошедший партнёр или null. */
export async function partnerSession(): Promise<LkPartner | null> {
  const jar = await cookies();
  return activeStaff(verifyLkToken(jar.get(LK_COOKIE)?.value, Date.now()));
}

/** Для ручек `/api/lk/*`: вошедший партнёр по cookie запроса или null. */
export async function partnerOfRequest(req: Request, now = Date.now()): Promise<LkPartner | null> {
  return activeStaff(verifyLkToken(lkCookieFromHeader(req.headers.get("cookie")), now));
}

/** Для страниц кабинета: не вошёл — на вход. */
export async function requirePartner(): Promise<LkPartner> {
  const p = await partnerSession();
  if (!p) redirect("/lk/vhod");
  return p;
}
