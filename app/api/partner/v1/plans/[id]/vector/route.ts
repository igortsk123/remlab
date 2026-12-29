import { floorplanResult } from "@/contracts/trial";
import { actorFromApiKey } from "@/lib/access/actor";
import { jobAccess } from "@/lib/access/jobs";
import { papiFail, papiJson, PARTNER_HEADERS } from "@/lib/partner-api/http";
import { partnerJobResult } from "@/lib/partner-api/repo";
import { partnerVectorOf, vectorSvg } from "@/lib/partner-api/vector";
import { validId } from "@/lib/trial/http";
import { jsonOf } from "@/lib/trial/sql";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Чертёж планировки партнёра (план partner-api-01 § «Ручки v1» п. 3; П3): `?format=json` (по умолчанию) или `svg` — та же геометрия.
// Только своё задание (чужое — 404). Ступень 1: чертёж — когда планировка готова (`ready`); «Утвердить» и `409 not_approved` — ступень 2 (К3).
// Наружу — закрытый список полей (`contracts/partner-api.ts:partnerVector`), без следов способа.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const who = await actorFromApiKey(req, { readStopped: true });
  if ("res" in who) return who.res;
  const format = new URL(req.url).searchParams.get("format") ?? "json";
  if (format !== "json" && format !== "svg") return papiFail(400, "bad_format");
  const { id } = await ctx.params;
  const j = validId(id) ? await partnerJobResult(who.partner.partnerId, id) : null;
  if (!j) return papiFail(404, "not_found");
  const acc = await jobAccess(who.actor, id, "view");   // ключ агента — только свои задания, чужое той же компании — 403
  if (!acc.ok) return papiFail(acc.status, acc.error);
  if (j.status !== "done" || j.result == null) return papiFail(409, "not_ready");
  const parsed = floorplanResult.safeParse(jsonOf(j.result));
  if (!parsed.success) return papiFail(500, "internal");
  const v = partnerVectorOf(j.id, j.partner_ref, j.result_version, parsed.data);
  if (format === "json") return papiJson(v);
  return new Response(vectorSvg(v), { status: 200, headers: { ...PARTNER_HEADERS, "Content-Type": "image/svg+xml; charset=utf-8",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'", "Content-Disposition": `inline; filename="plan-${j.id}.svg"` } });
}
