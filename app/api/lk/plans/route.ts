// Экран «Задания»: список своих заданий партнёра (статусы, срок тура, «Ваш номер»), страницы по 20, фильтр и поиск. Нет сессии — 401.
// Чужих заданий, файлов, ключей и текста объявления в ответе нет.

import { NextResponse } from "next/server";
import { actorFromRequest } from "@/lib/access/actor";
import { jobScopeSql } from "@/lib/access/jobs";
import { can } from "@/lib/access/roles";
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
  const a = await actorFromRequest(req);   // остановленная компания читает список готового (readOnly), остановленный сотрудник — нет
  if (!a) return NextResponse.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  if (!can(a, "plans.view.all") && !can(a, "plans.view.own")) return NextResponse.json({ error: "forbidden_perm" }, { status: 403, headers: NO_STORE });
  const q = parseQuery(new URL(req.url).searchParams);
  // администратор и бухгалтер видят все задания компании, агент — только свои (`jobScopeSql`)
  return NextResponse.json(await listPlans(a.partnerId, q, a.readOnly, tourOrigin(req), jobScopeSql(a, "j")), { headers: NO_STORE });
}
