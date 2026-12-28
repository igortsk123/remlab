import { guard } from "@/lib/ratelimit/http";
import { apiOpen } from "@/lib/trial/buyer-gate";
import { TRIAL_HEADERS } from "@/lib/trial/config";
import { fail, trialJson } from "@/lib/trial/http";
import { jobResult } from "@/lib/trial/repo-public";
import { openTrialId } from "@/lib/trial/open-id";
import { editorGateForKey } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// JSON результата (`contracts/trial.ts:floorplanResult`) для серого тура. ETag = result_version: страница шлёт
// If-None-Match и получает 304 без тела. Кэшам — no-store (ключ ссылки). Не готов — 404 not_ready; снят — 410.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  const open = await openTrialId(id);
  const denied = open ? await editorGateForKey(req, id) : null;      // Z177: агент (с ключом) — только по сессии; покупатель (без ключа) — ворота ниже
  if (denied) return denied;
  const r = open ? await jobResult(id) : undefined;
  if (!r) return fail(404, "not_found");
  if (r === "expired") return fail(410, "expired");
  if (r === "not_ready") return fail(404, "not_ready");
  // ворота покупателя (T-20261112-40, `buyer-gate.ts`): геометрия плана — до подтверждения только по ключу агента `?k=`
  if (!(await apiOpen(req, id))) return fail(403, "not_active");
  const etag = `"v${r.version}"`;
  if (req.headers.get("if-none-match") === etag) {
    return new Response(null, { status: 304, headers: { ...TRIAL_HEADERS, ETag: etag } });
  }
  return trialJson({ ok: true, version: r.version, result: r.result }, 200, { ETag: etag });
}
