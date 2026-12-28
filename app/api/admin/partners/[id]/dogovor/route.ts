// /api/admin/partners/{id}/dogovor — подписанный договор партнёра (Z179). Только владелец («Админ»), иначе 404.
//   GET  — что сейчас в карточке и последние загрузки с разбором («было → станет»); сами файлы не отдаёт.
//   POST — загрузка: тело = сам файл (PDF / JPEG / PNG, до 10 МБ), имя — заголовок `x-file-name` (URL-кодированный). Ответ: { id, povtor, status, error? }.
// Разбор запускается тут же (до ~минуты); до «Подставить» карточка партнёра не меняется (`/dogovor/{scanId}`).

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { MAX_BAJT, spisok, zagruzit } from "@/lib/partner/dogovor-repo";
import { dogovorFail } from "@/lib/partner/dogovor-http";

export const dynamic = "force-dynamic";

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const { id } = await ctx.params;
  try {
    const r = await spisok(id);
    return r.ok ? Response.json(r, { headers: NO_STORE }) : dogovorFail(r.error);
  } catch {
    return serverError();
  }
}

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const { id } = await ctx.params;
  const len = Number(req.headers.get("content-length") ?? "0");
  if (Number.isFinite(len) && len > MAX_BAJT + 1024) return dogovorFail("too_big");   // читать тело не начинаем
  let name = "";
  try {
    name = decodeURIComponent(req.headers.get("x-file-name") ?? "");
  } catch {
    name = "";
  }
  try {
    const body = Buffer.from(await req.arrayBuffer());
    const r = await zagruzit(id, { name, body }, { actor: adminActorOfRequest(req) });
    return r.ok ? Response.json(r, { headers: NO_STORE }) : dogovorFail(r.error);
  } catch {
    return serverError();
  }
}
