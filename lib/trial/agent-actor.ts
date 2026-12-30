// Z177 · зона Г: кто открывает редактор. Сейчас — сессия кабинета (`lib/lk/auth.ts`); роль «агент» придёт с миграцией и `lib/access` зоны А
// (`actorFromRequest` / `actorFromSession`): тогда обе функции ниже заменяются их вызовом, форма `AgentActor` та же.

import { partnerOfRequest, partnerSession } from "@/lib/lk/auth";
import type { AgentActor } from "@/lib/trial/agent-link";

// `role` у LkPartner — прежний вид для старых экранов (агент там «accountant»); настоящая роль — `staffRole` (a6, G03: агент видел «Нет права создавать задания»).
const toActor = (p: { id: string; staffId: number; staffRole: string; canTry: boolean }): AgentActor => ({
  partnerId: p.id, staffId: p.staffId, role: p.staffRole === "admin" || p.staffRole === "agent" ? p.staffRole : "accountant", canTry: p.canTry,
});

/** Для ручек `/api/*`: вошедший по cookie запроса или null. */
export async function agentActorOfRequest(req: Request): Promise<AgentActor | null> {
  const p = await partnerOfRequest(req);
  return p ? toActor(p) : null;
}

/** Для страниц: вошедший или null. */
export async function agentActorOfSession(): Promise<AgentActor | null> {
  const p = await partnerSession();
  return p ? toActor(p) : null;
}

/** Для страницы /try (Z177-n44): вошёл, но компания остановлена — `partnerSession()` без `readStopped` такого не видит, и экран писал «Войдите в кабинет». */
export async function companyStoppedOfSession(): Promise<boolean> {
  return (await partnerSession(true))?.stopped === true;
}
