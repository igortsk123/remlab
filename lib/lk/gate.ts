// Общий вход ручек кабинета, которые меняют данные: чужой Origin — 403, нет сессии — 401, роль не та — 403 `forbidden_role`, частота — 429 (на партнёра, окно 10 минут).
// Роль (дыра 7, Z130): ключи сайта и адрес/секрет вебхука — только `admin`; бухгалтеру (`accountant`) — счета и лимит.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { partnerOfRequest, type LkRole } from "@/lib/lk/auth";
import { checkLimits } from "@/lib/ratelimit";

const NO_STORE = { "Cache-Control": "no-store" };
export const json = (body: unknown, status = 200, extra: Record<string, string> = {}): Response => NextResponse.json(body, { status, headers: { ...NO_STORE, ...extra } });

export async function gate(req: Request, key: string, limit: number, opts: { role?: LkRole; readStopped?: boolean } = {}): Promise<{ id: string; staffId: number } | Response> {
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  const p = await partnerOfRequest(req, Date.now(), opts.readStopped === true);   // остановленный: только ручки, что просят readStopped (чтение готового); остальным — как не вошёл
  if (!p) return json({ error: "unauthorized" }, 401);
  if (opts.role && p.role !== opts.role) return json({ error: "forbidden_role" }, 403);
  const rate = await checkLimits({ paid: false, rules: [{ key: `${key}:${p.id}`, limit, windowSec: 600 }] });
  if (!rate.ok) return json({ error: "rate" }, 429, { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
  return { id: p.id, staffId: p.staffId };
}

/** Тело запроса как объект (кривое или пустое — `{}`). */
export async function bodyOf(req: Request): Promise<Record<string, unknown>> {
  try {
    const b = (await req.json()) as unknown;
    return b && typeof b === "object" ? (b as Record<string, unknown>) : {};
  } catch {
    return {};
  }
}
