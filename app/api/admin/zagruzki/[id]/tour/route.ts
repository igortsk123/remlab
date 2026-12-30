// GET /api/admin/zagruzki/{id}/tour — кнопка «Открыть тур» в «Админ → Загрузки» (Z177-n79, владелец TG 689): сотрудник открывает тур готового задания, даже если
// покупателю он ещё «не активирован» (ворота `lib/trial/buyer-gate.ts`). Сама ручка только проверяет вход и ведёт на `/try/<id>/tour` (302): обход ворот — в самом туре
// и только по подписанной cookie «Админ» на сервере (не по параметру адреса). Ссылку покупателя это не гасит и не активирует; в журнал — «открыл тур».
// Не вошёл — 401; задание не найдено или тура ещё нет (не «Готово») — 404 без перехода и без записи в журнал.

import { sql } from "drizzle-orm";
import { auditInsert } from "@/lib/admin/audit";
import { NO_STORE, serverError } from "@/lib/admin/http";
import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { shortId } from "@/lib/admin/uploads-view";
import { db } from "@/lib/db";
import { guard } from "@/lib/ratelimit/http";
import { validId } from "@/lib/trial/http";
import { rows } from "@/lib/trial/sql";

export const dynamic = "force-dynamic";

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return Response.json({ error: "unauthorized" }, { status: 401, headers: NO_STORE });
  const limited = await guard(req, "admin");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id)) return Response.json({ error: "no_tour" }, { status: 404, headers: NO_STORE });
  try {
    const [j] = await rows<{ partner_id: string | null; status: string }>(sql`select partner_id, status from trial_jobs where id = ${id}`);
    if (!j || j.status !== "done") return Response.json({ error: "no_tour" }, { status: 404, headers: NO_STORE });
    await db().execute(auditInsert("admin.tour_open", j.partner_id, { job: shortId(id) }, adminActorOfRequest(req)));
    return new Response(null, { status: 302, headers: { ...NO_STORE, Location: `/try/${encodeURIComponent(id)}/tour` } });
  } catch {
    return serverError();
  }
}
