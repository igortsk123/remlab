// GET /api/admin/partners/[id]/schetchiki — итоги партнёра для шапки его страницы (Z177-n95): счета к оплате, сотрудники с доступом, ключи, загрузки за 30 дней,
// срок остатка. Только владелец; иначе 404 (как все ручки «Админ»). Нет такого партнёра — 404 `{error:"not_found"}`.

import { isAdminRequest } from "@/lib/admin/session";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { schetchikiOf } from "@/lib/admin/schetchiki";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ id: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  const id = (await params).id;
  if (id.length > 64) return Response.json({ error: "not_found" }, { status: 404, headers: NO_STORE });
  try {
    const s = await schetchikiOf(id);
    if (!s) return Response.json({ error: "not_found" }, { status: 404, headers: NO_STORE });
    return Response.json(s, { headers: NO_STORE });
  } catch {
    return serverError();
  }
}
