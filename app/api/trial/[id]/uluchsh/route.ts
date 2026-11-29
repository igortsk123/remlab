import { trialUluchshCommentIn, trialUluchshView } from "@/contracts/trial-uluchsh";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { fail, parseBody, trialJson, validId } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { addUluchshComment, uluchshRow } from "@/lib/trial/repo-uluchsh";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// /try С3 улучшатель на Э2 (план try-uluchshatel-01): плашка и окно «исходное / улучшенное / задание / комментарий». ТОЛЬКО по ссылке владельца —
// верный `?o=` (ADR-0418: демо-гости и покупатель служебного не видят); без него — 404 как «нет такого» (ручка себя не выдаёт).
// GET — состояние шага (null — шага не было: лист не плохой), секунды от загрузки, есть ли картинка; путь на диске наружу не уходит.
// POST — комментарий для обучения (отметка `learn` с шагом `uluchshatel`); пустой — 400, шага не было — 409.

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  const r = await uluchshRow(id);
  if (!r) return fail(404, "not_found");
  // путь на диске наружу не уходит: схема вида строгая (zod убирает лишние поля)
  return trialJson({ ok: true, uluchsh: trialUluchshView.parse(r) });
}

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  const body = await parseBody(req, trialUluchshCommentIn, 16 * 1024);
  if (body instanceof Response) return body;
  const comment = body.comment.trim();
  if (!comment) return fail(400, "empty");
  const r = await addUluchshComment(id, comment);
  if (!r.ok) return fail(r.error === "not_found" ? 404 : 409, r.error);
  return trialJson({ ok: true, id: r.id, createdAt: r.createdAt }, 201);
}
