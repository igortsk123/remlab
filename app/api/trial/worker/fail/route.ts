import { trialFailIn } from "@/contracts/trial";
import { workerGuard } from "@/lib/trial/auth";
import { trialWaitCapMin } from "@/lib/trial/config";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { failJob } from "@/lib/trial/repo-worker";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Сбой задания у воркера: `retryable` и попытки есть → снова в очередь через `retryAfterSec` (30 с); иначе failed.
// `waiting_capacity` — DEV занят дольше минуты: задание вернулось, попытка не потрачена. 409 — аренда потеряна.
// Ждало мощности дольше потолка (Z120 шаг 4, `trialWaitCapMin`) — задание закрыто честным отказом `stale`, ответ `{status: "failed",
// potolok: "ozhidanie", minut}`: по нему воркер шлёт тревогу директору (`tools/floorplan/worker.py:Worker.fail`).
export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, trialFailIn);
  if (body instanceof Response) return body;
  const r = await failJob(body);
  if (r === "lease_lost") return fail(409, "lease_lost");
  return trialJson(r === "wait_cap" ? { ok: true, status: "failed", potolok: "ozhidanie", minut: trialWaitCapMin() } : { ok: true, status: r });
}
