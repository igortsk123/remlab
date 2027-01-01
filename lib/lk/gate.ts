// Общий вход ручек кабинета, которые меняют данные: чужой Origin — 403, нет сессии — 401, роль не та — 403 `forbidden_role`, частота — 429 (на партнёра, окно 10 минут).
// Роль (дыра 7, Z130): ключи сайта и адрес/секрет вебхука — только `admin`; бухгалтеру (`accountant`) — счета и лимит.
// Z177: `perm` — право из `lib/access/roles.ts` (новые ручки — `lib/access/guard.ts:requirePerm`). Агент (у `role` он «accountant» для старых экранов) проходит
// только ворота с `perm`, который у него есть: `role: "accountant"` агенту не открывает права бухгалтера.
// Р2 (сборка c2, 28.12): остановленная компания — любое изменение 403 `company_stopped`; 401 — только без сессии (одно на c2, a1, a3, r12).

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { can, type Perm } from "@/lib/access/roles";
import { staffOfRequest, type LkPartner, type LkRole } from "@/lib/lk/auth";
import { checkLimits } from "@/lib/ratelimit";

const NO_STORE = { "Cache-Control": "no-store" };
export const json = (body: unknown, status = 200, extra: Record<string, string> = {}): Response => NextResponse.json(body, { status, headers: { ...NO_STORE, ...extra } });

export async function gate(req: Request, key: string, limit: number, opts: { role?: LkRole; perm?: Perm; readStopped?: boolean } = {}): Promise<{ id: string; staffId: number } | Response> {
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  const p = await staffOfRequest(req);   // остановленную компанию пускаем, чтобы ответить 403 company_stopped (Р2); ручки чтения готового просят readStopped
  if (!p) return json({ error: "unauthorized" }, 401);
  if (p.companyStopped && opts.readStopped !== true) return companyStopped();
  // по НАСТОЯЩЕЙ роли: старое `p.role` у агента и любого нового типа — «accountant», оно пустило бы их в ворота бухгалтера (Z4231; прежняя отдельная проверка агента — частный случай)
  if (opts.role && p.staffRole !== opts.role) return json({ error: "forbidden_role" }, 403);
  if (opts.perm && !can({ role: p.staffRole, staffId: p.staffId, canTry: p.canTry, canApi: p.canApi }, opts.perm)) return json({ error: "forbidden_perm" }, 403);
  const rate = await checkLimits({ paid: false, rules: [{ key: `${key}:${p.id}`, limit, windowSec: 600 }] });
  if (!rate.ok) return json({ error: "rate" }, 429, { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
  return { id: p.id, staffId: p.staffId };
}

/** Р2: кто вошёл — для ручек, что МЕНЯЮТ данные и проверяют вход сами (без `gate`). Нет сессии — 401 `unauthorized`; остановленная компания — 403 `company_stopped`. */
export async function lkWriter(req: Request, perm?: Perm): Promise<LkPartner | Response> {
  const p = await staffOfRequest(req);
  if (!p) return json({ error: "unauthorized" }, 401);
  if (p.companyStopped) return companyStopped();
  if (perm && !can({ role: p.staffRole, staffId: p.staffId, canTry: p.canTry, canApi: p.canApi }, perm)) return json({ error: "forbidden_perm" }, 403);   // `perm` — право для этой ручки (деньги: finance.invoice)
  return p;
}

/** Ответ остановленной компании на изменение (Р2) — один на весь кабинет. */
export const companyStopped = (): Response => json({ error: "company_stopped" }, 403);

/** Тело запроса как объект (кривое или пустое — `{}`). */
export async function bodyOf(req: Request): Promise<Record<string, unknown>> {
  try {
    const b = (await req.json()) as unknown;
    return b && typeof b === "object" ? (b as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}
