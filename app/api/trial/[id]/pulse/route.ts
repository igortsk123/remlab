import { guard } from "@/lib/ratelimit/http";
import { editKeyParam } from "@/lib/trial/edit-key";
import { fail, trialJson } from "@/lib/trial/http";
import { stampPulse } from "@/lib/trial/repo-pulse";
import { openTrialId } from "@/lib/trial/open-id";
import { editorGate } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Пульс страницы агента (Z30 Ф6, план fon-try-07): «страница открыта» — условие фото сразу (`lib/trial/auto-photos-fon.ts`). `POST ?k=<ключ правки>`, тела нет.
// 403 — нет права, 404 — нет задания, 410 — срок вышел; ответ 200 `{ok:true}` не говорит, включено ли фото сразу (страница этого не знает и не должна).
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!(await openTrialId(id))) return fail(404, "not_found");
  const denied = await editorGate(req, id);                         // Z177: права сотрудника при каждом обращении (TRY_LOGIN=1; иначе ничего)
  if (denied) return denied;
  const k = editKeyParam(req);
  if (k === null) return fail(403, "forbidden");
  const r = await stampPulse(id, k);
  return r.ok ? trialJson({ ok: true }) : fail(r.status, r.error);
}
