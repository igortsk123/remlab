import { trialOblastZhurnalIn, ZHURNAL_BODY_MAX } from "@/contracts/trial-dorabotka-worker";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson, validId } from "@/lib/trial/http";
import { saveOblastZhurnal } from "@/lib/trial/repo-dorabotka-worker";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// «Поправить рамкой» (Z44 К10): воркер доставляет журнал правки (К3) на том сайта — он на другой машине. Под текущей арендой строки `oblast` (`id`);
// запись появляется целиком (по описи `SOSTAV.json`) или не появляется; повтор — 200 `repeated`. 409 — аренды нет или на этот номер уже другая запись;
// 422 — опись не сходится; 500 `write_failed` — не записалось (воркер шлёт `fail` кодом `zhurnal`).
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const { id } = await ctx.params;
  const body = await parseBody(req, trialOblastZhurnalIn, ZHURNAL_BODY_MAX);
  if (body instanceof Response) return body;
  if (!validId(id) || body.id !== id) return fail(400, "bad_request");
  const r = await saveOblastZhurnal(body, body.files);
  if (r.ok) return trialJson({ ok: true, repeated: r.repeated });
  if (r.error === "lease_lost" || r.error === "zhurnal_exists") return fail(409, r.error);
  if (r.error === "bad_journal") return trialJson({ ok: false, error: r.error, detail: r.detail }, 422);
  return trialJson({ ok: false, error: r.error, detail: r.detail }, 500);
}
