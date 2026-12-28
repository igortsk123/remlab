// GET /api/admin/uploads/{id} — карточка одной загрузки (кадры 6, 6б). Только владелец, иначе 404. Открытие карточки пишется в журнал просмотров.
// Ключа агента в ответе нет: он — только по кнопке (`…/link`).

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { getCard } from "@/lib/admin/card";
import { publicOrigin } from "@/lib/http/origin";
import { seenOf } from "@/lib/trial/access-log";

export const dynamic = "force-dynamic";

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  const { id } = await ctx.params;
  try {
    const c = await getCard(id, publicOrigin(req), seenOf(req.headers), adminActorOfRequest(req));
    return c ? Response.json(c, { headers: NO_STORE }) : notFound();
  } catch {
    return serverError();
  }
}
