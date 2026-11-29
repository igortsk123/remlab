import { trialOwnerOpeningEditIn } from "@/contracts/trial";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { fail, parseBody, trialJson, validId } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { askOpeningEdit } from "@/lib/trial/repo-opening-edit";
import { ownerPlanView } from "@/lib/trial/repo-owner-plan";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Окна и двери ВЛАДЕЛЬЦА на странице итога Э4 (план try-skvoznoy-02, срез С4; T-try-S4). ТОЛЬКО по ссылке владельца — верный `?o=`
// (`lib/trial/owner-key.ts`); без него — 404 как «нет такого». Ручка агента `opening-edit` (ключ `k`) на пути Этажей остаётся закрытой.
// GET — что рисовать: версия данных, панели (комнаты, стены плана, проёмы с ключами), площади из плана для 3D, ход последней пересборки.
// POST — «Сохранить»: все правки одной панели разом (`trialOwnerOpeningEditIn`, ≤ 30 проёмов) → сразу пересборка `edit` (черновика нет):
// 202 `{edit}`; ничего не изменилось — 200 `unchanged`; 409 `stale` (страница видела старую версию, `version` — новая) / `busy` (идёт другая
// пересборка) / `not_ready`; 429 `edit_limit` (пересборок за сутки); 422 `bad_opening` / `too_many`; 410 `expired`. Воркер Этажей
// (`tools/floorplan/etazhi_edit.py`) пересобирает «стены и проёмы» и кладёт план с правками для 3D.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  const view = await ownerPlanView(id);
  if (!view) return fail(404, "not_found");
  return trialJson({ ok: true, ...view });
}

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  const body = await parseBody(req, trialOwnerOpeningEditIn, 16 * 1024);
  if (body instanceof Response) return body;
  const r = await askOpeningEdit(id, body, undefined, { owner: true });
  if (!r.ok) return trialJson({ ok: false, error: r.error, ...(r.version !== undefined ? { version: r.version } : {}) }, r.status);
  return trialJson({ ok: true, repeated: r.repeated, unchanged: r.unchanged, edit: r.edit }, r.unchanged ? 200 : 202);
}
