// POST /api/admin/uploads/{id}/test { test: boolean } — владелец ставит или снимает метку «тест» у задания (наши проверки API и кабинета). Только владелец, только с нашего сайта.
// Ответ 200 { ok: true }; 400 bad_body; 404 — нет такого задания / не владелец. Метка от тестового партнёра и от номера объявления z…/test… сама не снимается (в карточке кнопки нет).

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { setTestMark, validJobId } from "@/lib/admin/card";
import { foreignOrigin } from "@/lib/http/origin";

export const dynamic = "force-dynamic";

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const { id } = await ctx.params;
  if (!validJobId(id)) return notFound();
  const body = (await req.json().catch(() => null)) as { test?: unknown } | null;
  if (!body || typeof body.test !== "boolean") return Response.json({ error: "bad_body" }, { status: 400, headers: NO_STORE });
  try {
    return (await setTestMark(id, body.test, adminActorOfRequest(req))) ? Response.json({ ok: true }, { headers: NO_STORE }) : notFound();
  } catch {
    return serverError();
  }
}
