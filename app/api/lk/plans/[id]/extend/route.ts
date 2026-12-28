// Продлить тур задания на 365 дней за 1 планировку из пакета (договор п. 3.4): POST `{ expiresAt }` — срок, который человек видел на экране.
// Срок уже другой (двойной клик, вторая вкладка) — 409 `changed`, ничего не списано. Нет планировок — 402 `limit_exhausted`.
// Чужой Origin — 403; нет сессии — 401; чужое и несуществующее задание — 404; частота — 20 продлений за 10 минут на партнёра.

import { NextResponse } from "next/server";
import { requirePerm } from "@/lib/access/guard";
import { extendTour } from "@/lib/partner-api/limit";
import { validId } from "@/lib/trial/http";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };
const json = (body: unknown, status = 200, extra: Record<string, string> = {}): Response => NextResponse.json(body, { status, headers: { ...NO_STORE, ...extra } });

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const { id } = await ctx.params;
  // Право `plans.extend` (зона А): чужой Origin — 403, нет входа — 401, остановленная компания — 403 `company_stopped`, бухгалтер и агент — 403 `forbidden_perm`, частота — 20 за 10 минут
  const p = await requirePerm(req, "plans.extend", { rate: ["lk-plan-extend", 20] });
  if (p instanceof Response) return p;
  let until: unknown;
  try {
    until = ((await req.json()) as { expiresAt?: unknown } | null)?.expiresAt;
  } catch {
    until = undefined;
  }
  // На экране срок всегда есть; без него продлить нельзя (защита от «слепого» повтора)
  if (typeof until !== "string" || !Number.isFinite(Date.parse(until))) return json({ error: "bad_request" }, 400);
  if (!validId(id)) return json({ error: "not_found" }, 404);
  const r = await extendTour(p.partnerId, id, new Date(Date.parse(until)).toISOString(), undefined, p.staffId);
  if (r.ok) return json({ ok: true, expiresAt: r.expiresAt, remaining: r.remaining });
  if (r.error === "not_found") return json({ error: "not_found" }, 404);
  if (r.error === "not_done") return json({ error: "not_done" }, 409);
  if (r.error === "changed") return json({ error: "changed" }, 409);
  if (r.error === "limit_exhausted") return json({ error: "limit_exhausted" }, 402);
  if (r.error === "not_migrated") return json({ error: "not_migrated" }, 503);
  return json({ error: "company_stopped" }, 403);   // stopped (компанию остановили между проверкой и списанием)
}
