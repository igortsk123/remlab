// POST /api/admin/uploads/{id}/event { action } — браузер сообщил, что владелец скопировал ссылку или открыл ссылку покупателя (кадр 9: журнал просмотров).
// Принимает только три действия из списка; открытие карточки и показ ключа сервер пишет сам. Только владелец, только с нашего сайта.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";
import { noteEvent, validJobId } from "@/lib/admin/card";
import { isClientEvent } from "@/lib/admin/card-view";
import { foreignOrigin } from "@/lib/http/origin";
import { seenOf } from "@/lib/trial/access-log";

export const dynamic = "force-dynamic";

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const { id } = await ctx.params;
  if (!validJobId(id)) return notFound();
  const b = await readJson(req);
  if (!b || !isClientEvent(b.action)) return Response.json({ error: "bad_action" }, { status: 400, headers: NO_STORE });
  try {
    return (await noteEvent(id, b.action, seenOf(req.headers), adminActorOfRequest(req))) ? Response.json({ ok: true }, { headers: NO_STORE }) : notFound();
  } catch {
    return serverError();
  }
}
