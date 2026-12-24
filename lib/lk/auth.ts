// Кто вошёл в кабинет партнёра: cookie → партнёр из базы. Партнёр удалён или остановлен — как не вошёл (остановленный не работает и в API).
// Каждый запрос сверяется с базой: остановили партнёра — кабинет закрылся сразу, не через 12 часов.

import { sql } from "drizzle-orm";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { LK_COOKIE, lkCookieFromHeader, verifyLkToken } from "@/lib/lk/session";
import { KEY_RE, partnerByApiKey } from "@/lib/partner-api/keys";
import { rows } from "@/lib/trial/sql";

export type LkPartner = { id: string; name: string };

async function activePartner(id: string | null): Promise<LkPartner | null> {
  if (!id) return null;
  const [p] = await rows<{ id: string; name: string }>(sql`select id, name from partners where id = ${id} and not stopped limit 1`);
  return p ?? null;
}

/** Для серверных страниц: вошедший партнёр или null. */
export async function partnerSession(): Promise<LkPartner | null> {
  const jar = await cookies();
  return activePartner(verifyLkToken(jar.get(LK_COOKIE)?.value, Date.now()));
}

/** Для ручек `/api/lk/*`: вошедший партнёр по cookie запроса или null. */
export async function partnerOfRequest(req: Request, now = Date.now()): Promise<LkPartner | null> {
  return activePartner(verifyLkToken(lkCookieFromHeader(req.headers.get("cookie")), now));
}

/** Для страниц кабинета: не вошёл — на вход. */
export async function requirePartner(): Promise<LkPartner> {
  const p = await partnerSession();
  if (!p) redirect("/lk/vhod");
  return p;
}

/** Ключ доступа → партнёр (ключ активен, право `api`, партнёр не остановлен). Не ключ или не тот — null. */
export async function partnerByAccessKey(raw: string): Promise<LkPartner | null> {
  const key = raw.trim();
  if (!KEY_RE.test(key)) return null;
  const found = await partnerByApiKey(key);
  return found ? activePartner(found.partnerId) : null;
}
