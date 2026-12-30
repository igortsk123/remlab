import { partnerError, partnerFurniture, partnerStatus, type PartnerPlanView } from "@/contracts/partner-api";
import { tourOrigin, tourPageUrl } from "@/lib/http/origin";
import { actorFromApiKey } from "@/lib/access/actor";
import { jobAccess } from "@/lib/access/jobs";
import { papiFail, papiJson } from "@/lib/partner-api/http";
import { partnerJob } from "@/lib/partner-api/repo";
import { validId } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Статус планировки партнёра (план partner-api-01 v4 § «Ручки v1» п. 2): только свои задания — чужое и несуществующее одинаково 404.
// Наружу — закрытый список полей (`partnerPlanView`): ни стадий конвейера, ни времени шагов, ни подробностей ошибки.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const who = await actorFromApiKey(req, { readStopped: true });
  if ("res" in who) return who.res;
  const { id } = await ctx.params;
  const j = validId(id) ? await partnerJob(who.partner.partnerId, id) : null;
  if (!j) return papiFail(404, "not_found");
  const acc = await jobAccess(who.actor, id, "view");   // ключ агента — только его задания (как в кабинете): чужое той же компании — 403 forbidden_perm; ключ компании — все
  if (!acc.ok) return papiFail(acc.status, acc.error);
  const status = partnerStatus(j.status);
  const view: PartnerPlanView = {
    id: j.id, externalRef: j.partner_ref, status, error: partnerError(status, j.error_code),
    createdAt: j.created_at, startedAt: j.started_at, finishedAt: j.finished_at, expiresAt: j.result_expires_at,
    tourUrl: j.tour_live ? tourPageUrl(tourOrigin(req), j.id) : null,
    furniture: partnerFurniture(status, j.error_code),
  };
  return papiJson(view);
}
