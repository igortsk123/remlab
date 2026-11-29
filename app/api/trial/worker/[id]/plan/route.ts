import { TRIAL_PLAN_MAX, trialPlanIn } from "@/contracts/trial";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson, validId } from "@/lib/trial/http";
import { savePlan } from "@/lib/trial/repo-plan";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Плоский план Этажей задания (plan.v1, `<задание>/opus/plan-clean.json`) для кнопки «Посмотреть в 3D» на странице итога Э4 (С1, владелец TG 2034).
// Bearer воркера, тело {id, plan} ≤ 2 млн знаков плана (= потолок просмотрщика Planwalk). Аренда не нужна, как у превью чертежа (`../source/route.ts`):
// воркер шлёт план после результата. Повтор безвреден — тот же файл `<id>.plan.json`. Отдаётся только владельцу по ключу `o` (`../../../[id]/plan/route.ts`).
const BODY_MAX = TRIAL_PLAN_MAX + 16 * 1024;

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const { id } = await ctx.params;
  const body = await parseBody(req, trialPlanIn, BODY_MAX);
  if (body instanceof Response) return body;
  if (!validId(id) || body.id !== id) return fail(404, "not_found");
  const text = JSON.stringify(body.plan);
  if (text.length > TRIAL_PLAN_MAX) return fail(413, "too_large");
  const r = await savePlan(id, text);
  if (!r.ok) return fail(r.error === "not_found" ? 404 : 410, r.error);
  return trialJson({ ok: true });
}
