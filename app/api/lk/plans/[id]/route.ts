// Одно задание кабинета: PATCH `{ label }` — «Ваш номер» (пусто или null — вернуть номер из API); DELETE — «Снять публикацию» (только готовое).
// Продление тура на 365 дней — соседняя ручка `extend/route.ts`.
// Чужой Origin — 403; нет сессии — 401; остановленная компания — 403 `company_stopped`; чужое и несуществующее задание — одинаково 404; частота — 60 правок и 20 снятий за 10 минут на партнёра.

import { NextResponse } from "next/server";
import { foreignOrigin } from "@/lib/http/origin";
import { lkWriter } from "@/lib/lk/gate";
import { revokePlan, setLabel } from "@/lib/lk/plans";
import { cleanLabel } from "@/lib/lk/plans-view";
import { checkLimits } from "@/lib/ratelimit";
import { validId } from "@/lib/trial/http";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };
const json = (body: unknown, status = 200, extra: Record<string, string> = {}): Response => NextResponse.json(body, { status, headers: { ...NO_STORE, ...extra } });

async function gate(req: Request, key: string, limit: number): Promise<{ id: string } | Response> {
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  const p = await lkWriter(req);   // нет сессии — 401, остановленная компания — 403 company_stopped (Р2)
  if (p instanceof Response) return p;
  const rate = await checkLimits({ paid: false, rules: [{ key: `${key}:${p.id}`, limit, windowSec: 600 }] });
  if (!rate.ok) return json({ error: "rate" }, 429, { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
  return { id: p.id };
}

export async function PATCH(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const { id } = await ctx.params;
  let label: unknown;
  try {
    label = ((await req.json()) as { label?: unknown } | null)?.label;
  } catch {
    label = undefined;
  }
  const clean = cleanLabel(label);
  if (clean === undefined) return json({ error: "bad_label" }, 400);      // кривой текст — отказ без счёта попыток
  const g = await gate(req, "lk-plan-label", 60);
  if (g instanceof Response) return g;
  if (!validId(id) || !(await setLabel(g.id, id, clean))) return json({ error: "not_found" }, 404);
  return json({ ok: true, label: clean });
}

export async function DELETE(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const { id } = await ctx.params;
  const g = await gate(req, "lk-plan-revoke", 20);
  if (g instanceof Response) return g;
  const r = validId(id) ? await revokePlan(g.id, id) : "not_found";
  if (r === "not_found") return json({ error: "not_found" }, 404);
  if (r === "not_done") return json({ error: "not_done" }, 409);
  return json({ ok: true });
}
