// Одно задание кабинета: PATCH `{ label }` — «Ваш номер» (пусто или null — вернуть номер из API); DELETE — «Снять публикацию» (только готовое).
// Продление тура на 365 дней — соседняя ручка `extend/route.ts`.
// Чужой Origin — 403; нет сессии — 401; остановленная компания — 403 `company_stopped`; чужое и несуществующее задание — одинаково 404; частота — 60 правок и 20 снятий за 10 минут на партнёра.

import { NextResponse } from "next/server";
import { requirePerm } from "@/lib/access/guard";
import { jobAccess } from "@/lib/access/jobs";
import type { Perm } from "@/lib/access/roles";
import { revokePlan, setLabel } from "@/lib/lk/plans";
import { cleanLabel } from "@/lib/lk/plans-view";
import { validId } from "@/lib/trial/http";

export const dynamic = "force-dynamic";
const NO_STORE = { "Cache-Control": "no-store" };
const json = (body: unknown, status = 200, extra: Record<string, string> = {}): Response => NextResponse.json(body, { status, headers: { ...NO_STORE, ...extra } });

// Право на ручку (`plans.edit` — «Ваш номер»; `plans.revoke` — «Снять»: бухгалтер и агент — 403 `forbidden_perm`) и на ЭТО задание (`jobAccess`: агент правит только своё).
// Чужая компания и несуществующее — 404; остановленная — 403 `company_stopped`; чужой Origin — 403; частота — на компанию.
async function gate(req: Request, key: string, limit: number, perm: Perm, id: string): Promise<{ id: string } | Response> {
  const a = await requirePerm(req, perm, { rate: [key, limit] });
  if (a instanceof Response) return a;
  if (!validId(id)) return json({ error: "not_found" }, 404);
  const j = await jobAccess(a, id, "edit");
  if (!j.ok) return json({ error: j.error }, j.status);
  return { id: a.partnerId };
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
  const g = await gate(req, "lk-plan-label", 60, "plans.edit", id);
  if (g instanceof Response) return g;
  if (!(await setLabel(g.id, id, clean))) return json({ error: "not_found" }, 404);
  return json({ ok: true, label: clean });
}

export async function DELETE(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const { id } = await ctx.params;
  const g = await gate(req, "lk-plan-revoke", 20, "plans.revoke", id);
  if (g instanceof Response) return g;
  const r = await revokePlan(g.id, id);
  if (r === "not_found") return json({ error: "not_found" }, 404);
  if (r === "not_done") return json({ error: "not_done" }, 409);
  return json({ ok: true });
}
