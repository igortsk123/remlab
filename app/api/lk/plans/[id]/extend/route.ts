// Продлить тур задания на 365 дней за 1 планировку из пакета (договор п. 3.4): POST `{ expiresAt }` — срок, который человек видел на экране.
// Срок уже другой (двойной клик, вторая вкладка) — 409 `changed`, ничего не списано. Нет планировок — 402 `limit_exhausted`.
// Чужой Origin — 403; нет сессии — 401; чужое и несуществующее задание — 404; частота — 20 продлений за 10 минут на партнёра.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { partnerOfRequest } from "@/lib/lk/auth";
import { extendTour } from "@/lib/partner-api/limit";
import { checkLimits } from "@/lib/ratelimit";
import { validId } from "@/lib/trial/http";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };
const json = (body: unknown, status = 200, extra: Record<string, string> = {}): Response => NextResponse.json(body, { status, headers: { ...NO_STORE, ...extra } });

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const { id } = await ctx.params;
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  const p = await partnerOfRequest(req);
  if (!p) return json({ error: "unauthorized" }, 401);
  const rate = await checkLimits({ paid: false, rules: [{ key: `lk-plan-extend:${p.id}`, limit: 20, windowSec: 600 }] });
  if (!rate.ok) return json({ error: "rate" }, 429, { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
  let until: unknown;
  try {
    until = ((await req.json()) as { expiresAt?: unknown } | null)?.expiresAt;
  } catch {
    until = undefined;
  }
  // На экране срок всегда есть; без него продлить нельзя (защита от «слепого» повтора)
  if (typeof until !== "string" || !Number.isFinite(Date.parse(until))) return json({ error: "bad_request" }, 400);
  if (!validId(id)) return json({ error: "not_found" }, 404);
  const r = await extendTour(p.id, id, new Date(Date.parse(until)).toISOString());
  if (r.ok) return json({ ok: true, expiresAt: r.expiresAt, remaining: r.remaining });
  if (r.error === "not_found") return json({ error: "not_found" }, 404);
  if (r.error === "not_done") return json({ error: "not_done" }, 409);
  if (r.error === "changed") return json({ error: "changed" }, 409);
  if (r.error === "limit_exhausted") return json({ error: "limit_exhausted" }, 402);
  return json({ error: "unauthorized" }, 401);   // stopped: остановленному партнёру кабинет и так закрыт
}
