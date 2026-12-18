import { workerGuard } from "@/lib/trial/auth";
import { trialJson } from "@/lib/trial/http";
import { queuedCount } from "@/lib/trial/repo-worker";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Сколько заданий стоит в очереди сервера (Bearer воркера). Воркер кладёт число в статус суточного потолка, пачка вычитает его из остатка (Z75).
export async function GET(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  return trialJson({ ok: true, queued: await queuedCount() });
}
