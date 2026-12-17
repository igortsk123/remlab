import { workerGuard } from "@/lib/trial/auth";
import { TRIAL_HEADERS } from "@/lib/trial/config";
import { fail, validId } from "@/lib/trial/http";
import { leasedRebuildBase } from "@/lib/trial/repo-rebuild-worker";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Данные страницы той версии, от которой считает пересборка `edit` (`id` — id пересборки), — воркеру ТОЛЬКО под её текущей арендой (заголовки
// X-Trial-Attempt и X-Trial-Lease, как у `rebuild/[id]/input`). Z30 Ф2б: ракурсы комнат, которых правка не коснулась, берутся из этой версии
// (`trial_bundle.reuse_cams`), считаются только правленые. 400 — кривые заголовки; 409 — аренды нет; 410 — файла версии нет (воркер считает всё заново).
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const { id } = await ctx.params;
  const attempt = Number(req.headers.get("x-trial-attempt"));
  const leaseToken = req.headers.get("x-trial-lease") ?? "";
  if (!validId(id) || !Number.isInteger(attempt) || attempt < 1 || !leaseToken) return fail(400, "bad_request");
  const got = await leasedRebuildBase({ id, attempt, leaseToken });
  if (!got) return fail(409, "lease_lost");
  if (got.text === null) return fail(410, "base_missing");
  return new Response(got.text, { headers: { ...TRIAL_HEADERS, "Content-Type": "application/json; charset=utf-8", "X-Trial-Base-Version": String(got.version) } });
}
