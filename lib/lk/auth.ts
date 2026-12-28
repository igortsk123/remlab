// Кто вошёл в кабинет партнёра: cookie → сотрудник → партнёр из базы. Сотрудник выключен или партнёр остановлен/удалён — как не вошёл
// (остановленный не работает и в API; в кабинете ему открыто только чтение готового — Z134). Каждый запрос сверяется с базой: остановили — кабинет закрылся сразу, не через 12 часов.
// Z177 зона А: у сотрудника есть роль `agent` и флаги can_try/can_api; вход, открытый раньше `partner_staff.sessions_after` (отзыв постоянного кода), не действует.
// Права решает `lib/access/roles.ts` по `staffRole` и флагам. Поле `role` — прежний вид для старых потребителей (меню, «Компания», `gate({role:"admin"})`):
// агент там выглядит как «не администратор» (`accountant`) — самое узкое из прежних значений; новые места смотрят `staffRole`.
// Остановленная компания (решения директора №2, п. 8; Z134): `partnerSession`/`partnerOfRequest` её пускают только с `readStopped`; `staffSession`/`staffOfRequest`
// (для `lib/access/actor.ts` и `lib/lk/gate.ts`) пускают всегда — права сводятся к чтению (`lib/access/roles.ts`), изменение — 403 `company_stopped` (Р2).
// `stopped` (a3) и `companyStopped` (a1) — одно и то же значение `partners.stopped`. Остановленный сотрудник — не пускается нигде.

import { sql } from "drizzle-orm";
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import type { StaffRole } from "@/lib/access/roles";
import { LK_COOKIE, lkCookieFromHeader, verifyLkSession } from "@/lib/lk/session";
import { rows } from "@/lib/trial/sql";

export type LkRole = "admin" | "accountant";
/** `stopped` — работа с партнёром остановлена: кабинет открыт ТОЛЬКО для чтения готового (читающие ручки и страницы просят `readStopped`; остальные его не видят).
 *  `companyStopped` — то же значение для `lib/access` (Z177). */
export type LkPartner = { id: string; name: string; staffId: number; role: LkRole; stopped: boolean;
  staffRole: StaffRole; canTry: boolean; canApi: boolean; companyStopped: boolean };

/** Прежний вид роли для старых потребителей: агент — как «не администратор». */
export const legacyRole = (r: StaffRole): LkRole => (r === "admin" ? "admin" : "accountant");

async function activeStaff(s: { staffId: number; issuedAt: number } | null, readStopped = false): Promise<LkPartner | null> {
  if (!s) return null;
  const [r] = await rows<{ id: string; name: string; staff_id: string; role: StaffRole; can_try: boolean; can_api: boolean; stopped: boolean }>(sql`
    select p.id, p.name, st.id as staff_id, st.role, st.can_try, st.can_api, p.stopped from partner_staff st join partners p on p.id = st.partner_id
    where st.id = ${s.staffId} and st.active and (${readStopped} or not p.stopped)
      and (st.sessions_after is null or st.sessions_after <= to_timestamp(${s.issuedAt / 1000})) limit 1`);
  return r ? { id: r.id, name: r.name, staffId: Number(r.staff_id), role: legacyRole(r.role), stopped: r.stopped, staffRole: r.role,
    canTry: r.role === "agent" && r.can_try, canApi: r.role === "agent" && r.can_api, companyStopped: r.stopped } : null;
}

/** Для серверных страниц: вошедший партнёр или null. */
export async function partnerSession(readStopped = false): Promise<LkPartner | null> {
  const jar = await cookies();
  return activeStaff(verifyLkSession(jar.get(LK_COOKIE)?.value, Date.now()), readStopped);
}

/** Для ручек `/api/lk/*`: вошедший партнёр по cookie запроса или null. */
export async function partnerOfRequest(req: Request, now = Date.now(), readStopped = false): Promise<LkPartner | null> {
  return activeStaff(verifyLkSession(lkCookieFromHeader(req.headers.get("cookie")), now), readStopped);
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

/** Z177: вошедший сотрудник с остановленной компанией тоже (`companyStopped: true`, только чтение). Для `lib/access/actor.ts`. */
export async function staffSession(): Promise<LkPartner | null> {
  const jar = await cookies();
  return activeStaff(verifyLkSession(jar.get(LK_COOKIE)?.value, Date.now()), true);
}

/** Z177: как `partnerOfRequest(req, now, true)` — для `lib/access/actor.ts` и `lib/lk/gate.ts` (остановленной — 403 `company_stopped`, Р2). */
export async function staffOfRequest(req: Request, now = Date.now()): Promise<LkPartner | null> {
  return activeStaff(verifyLkSession(lkCookieFromHeader(req.headers.get("cookie")), now), true);
}
