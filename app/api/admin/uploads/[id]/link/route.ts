// POST /api/admin/uploads/{id}/link — «Показать» ссылку агента (кадр 6). Только владелец, только с нашего сайта (POST, чужой Origin — 403).
// Ответ 200 { agentUrl } — ссылка с ключом; 409 not_saved (ключ не сохранялся), 410 gone (тур истёк), 503 no_secret (на сервере нет секрета шифра).
// Каждый показ пишется дважды: строка `key_view` в журнале доступа (IP и браузер владельца) и «Показал ссылку агента» в журнале просмотров.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { revealAgent, validJobId } from "@/lib/admin/card";
import { foreignOrigin, publicOrigin } from "@/lib/http/origin";
import { seenOf } from "@/lib/trial/access-log";

export const dynamic = "force-dynamic";

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const { id } = await ctx.params;
  if (!validJobId(id)) return notFound();
  try {
    const r = await revealAgent(id, publicOrigin(req), seenOf(req.headers), adminActorOfRequest(req));
    return r.ok ? Response.json({ agentUrl: r.agentUrl }, { headers: NO_STORE }) : Response.json({ error: r.error }, { status: r.status, headers: NO_STORE });
  } catch {
    return serverError();
  }
}
