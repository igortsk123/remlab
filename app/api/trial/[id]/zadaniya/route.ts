import { trialStepCommentIn } from "@/contracts/trial";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { fail, parseBody, trialJson, validId } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { addStepComment, ownerZadaniya } from "@/lib/trial/repo-zadaniya";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Служебные кнопки владельца «Задание / Комментарий» у шагов с моделью (T-try-S3 ч.2, владелец TG 2376): тексты заданий Gemini (`labels`) и Opus (`reader`)
// с версией и md5 + комментарий к шагу. ТОЛЬКО по ссылке владельца — верный `?o=` (ADR-0418: демо-гости и покупатель служебного не видят); без него —
// 404 как «нет такого» (ручка себя не выдаёт). GET — список заданий (пусто — кнопок нет). POST — комментарий (отметка `learn` с шагом); пустой — 400,
// шага у этого задания не было — 409. Улучшатель — своя ручка (`/uluchsh`).

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  return trialJson({ ok: true, zadaniya: await ownerZadaniya(id) });
}

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  const body = await parseBody(req, trialStepCommentIn, 16 * 1024);
  if (body instanceof Response) return body;
  const r = await addStepComment(id, body.shag, body.comment);
  if (!r.ok) return fail(r.error === "not_found" ? 404 : 409, r.error);
  return trialJson({ ok: true, id: r.id, createdAt: r.createdAt }, 201);
}
