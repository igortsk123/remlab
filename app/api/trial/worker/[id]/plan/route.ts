import { TRIAL_PLAN_MAX, trialPlanUploadIn } from "@/contracts/trial";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson, validId } from "@/lib/trial/http";
import { readOrigPlanText, savePlan, savePlanVersion } from "@/lib/trial/repo-plan";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Плоский план Этажей задания (plan.v1, `<задание>/opus/plan-clean.json`) для кнопки «Посмотреть в 3D» на странице итога Э4 (С1, владелец TG 2034).
// Bearer воркера, тело {id, plan} ≤ 2 млн знаков плана (= потолок просмотрщика Planwalk). Аренда не нужна, как у превью чертежа (`../source/route.ts`):
// воркер шлёт план после результата. Повтор безвреден — тот же файл `<id>.plan.json`. Отдаётся только владельцу по ключу `o` (`../../../[id]/plan/route.ts`).
// С4 (T-try-S4): `edited: true` — план с правками окон и дверей владельца (меняется только текущий, исходный остаётся); GET — исходный план
// агента, на который воркер кладёт правки (`tools/floorplan/plan_edits.py`).
const BODY_MAX = TRIAL_PLAN_MAX + 16 * 1024;

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const { id } = await ctx.params;
  const body = await parseBody(req, trialPlanUploadIn, BODY_MAX);
  if (body instanceof Response) return body;
  if (!validId(id) || body.id !== id) return fail(404, "not_found");
  const text = JSON.stringify(body.plan);
  if (text.length > TRIAL_PLAN_MAX) return fail(413, "too_large");
  const r = body.version !== undefined ? await savePlanVersion(id, body.version, text) : await savePlan(id, text, undefined, body.edited === true);
  if (!r.ok) return fail(r.error === "not_found" ? 404 : 410, r.error);
  return trialJson({ ok: true });
}

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const { id } = await ctx.params;
  if (!validId(id)) return fail(404, "not_found");
  const text = await readOrigPlanText(id);
  if (text === null) return fail(404, "not_found");
  return trialJson({ ok: true, plan: JSON.parse(text) as unknown });
}
