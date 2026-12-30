// GET /api/admin/zhurnal?partner_id=<id>&vid=vse|nastrojki|prosmotry&page= — журнал одного партнёра для вкладки «Журнал» (Z177-n54е, n56): точный id, не фильтр по имени.
// Только владелец; иначе 404. Нет partner_id — 400; нет такого партнёра — 404 `{error:"not_found"}`.

import { isAdminRequest } from "@/lib/admin/session";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { parseZhurnal, zhurnalPartnera } from "@/lib/admin/zhurnal-partnera";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  const q = parseZhurnal(new URL(req.url).searchParams);
  if (!q.partnerId) return Response.json({ error: "bad_request" }, { status: 400, headers: NO_STORE });
  try {
    const j = await zhurnalPartnera(q.partnerId, q.vid, q.page);
    if (!j) return Response.json({ error: "not_found" }, { status: 404, headers: NO_STORE });
    return Response.json(j, { headers: NO_STORE });
  } catch {
    return serverError();
  }
}
