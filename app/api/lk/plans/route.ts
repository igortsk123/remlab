// Экран «Задания»: список своих заданий партнёра (статусы, срок тура, «Ваш номер»), страницы по 20, фильтр и поиск. Нет сессии — 401.
// Чужих заданий, файлов, ключей и текста объявления в ответе нет.

import { NextResponse } from "next/server";
import { partnerOfRequest } from "@/lib/lk/auth";
import { listPlans } from "@/lib/lk/plans";
import { parseQuery } from "@/lib/lk/plans-view";
import { cabinetUpload } from "@/lib/lk/upload";
import { foreignOrigin } from "@/lib/http/origin";
import { checkLimits } from "@/lib/ratelimit";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
const NO_STORE = { "Cache-Control": "no-store" };

// POST — «Загрузить планировку» (multipart, поле `file`): тот же приём, что у API партнёров, задание сразу в списке «Заданий» (`lib/lk/upload.ts`).
// Чужой Origin — 403; нет сессии — 401; частота — 30 загрузок за 10 минут; нет планировок в пакете — 402 `limit_exhausted`.
export async function POST(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req);
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  if (foreignOrigin(req)) return NextResponse.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const rate = await checkLimits({ paid: false, rules: [{ key: `lk-plan-upload:${p.id}`, limit: 30, windowSec: 600 }] });
  if (!rate.ok) return NextResponse.json({ error: "rate" }, { status: 429, headers: { ...NO_STORE, "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) } });
  const r = await cabinetUpload(req, p.id);
  return NextResponse.json(r.body, { status: r.status, headers: { ...NO_STORE, ...(r.retryAfter ? { "Retry-After": String(r.retryAfter) } : {}) } });
}

export async function GET(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req, Date.now(), true);   // остановленный читает список готового
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  const q = parseQuery(new URL(req.url).searchParams);
  return NextResponse.json(await listPlans(p.id, q, p.stopped), { headers: NO_STORE });
}
