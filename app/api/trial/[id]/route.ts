import { guard } from "@/lib/ratelimit/http";
import { editKeyParam } from "@/lib/trial/edit-key";
import { fail, trialJson } from "@/lib/trial/http";
import { jobView } from "@/lib/trial/repo-public";
import { openTrialId } from "@/lib/trial/open-id";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Статус задания для страницы `/try/<id>` (опрос раз в 1,5 с): шаги, время, очередь, жив ли воркер. Кривой и
// неизвестный ключ неразличимы — 404; результат снят по сроку — 410. Таблица комнат (Э2, слова человека) — только с ключом правки `?k=`.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  const v = (await openTrialId(id)) ? await jobView(id, editKeyParam(req)) : undefined;
  if (!v) return fail(404, "not_found");
  if (v === "expired") return fail(410, "expired");
  return trialJson({ ok: true, job: v });
}
