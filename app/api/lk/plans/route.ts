// Экран «Задания»: список своих заданий партнёра (статусы, срок тура, «Ваш номер»), страницы по 20, фильтр и поиск. Нет сессии — 401.
// Чужих заданий, файлов, ключей и текста объявления в ответе нет.

import { NextResponse } from "next/server";
import { partnerOfRequest } from "@/lib/lk/auth";
import { listPlans } from "@/lib/lk/plans";
import { tourOrigin } from "@/lib/http/origin";
import { parseQuery } from "@/lib/lk/plans-view";
import { cabinetUpload } from "@/lib/lk/upload";
import { requirePerm } from "@/lib/access/guard";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";
const NO_STORE = { "Cache-Control": "no-store" };

// POST — «Загрузить планировку» (multipart, поле `file`): тот же приём, что у API партнёров, задание сразу в списке «Заданий» (`lib/lk/upload.ts`).
// Чужой Origin — 403; нет сессии — 401; частота — 30 загрузок за 10 минут; нет планировок в пакете — 402 `limit_exhausted`.
export async function POST(req: Request): Promise<Response> {
  // Право `plans.create.lk` (зона А): чужой Origin — 403, нет входа — 401, остановленная компания — 403 `company_stopped`, бухгалтер и агент без флага — 403 `forbidden_perm`, частота — 429
  const a = await requirePerm(req, "plans.create.lk", { rate: ["lk-plan-upload", 30] });
  if (a instanceof Response) return a;
  const r = await cabinetUpload(req, a);
  return NextResponse.json(r.body, { status: r.status, headers: { ...NO_STORE, ...(r.retryAfter ? { "Retry-After": String(r.retryAfter) } : {}) } });
}

export async function GET(req: Request): Promise<Response> {
  const p = await partnerOfRequest(req, Date.now(), true);   // остановленный читает список готового
  if (!p) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  const q = parseQuery(new URL(req.url).searchParams);
  return NextResponse.json(await listPlans(p.id, q, p.stopped, tourOrigin(req)), { headers: NO_STORE });
}
