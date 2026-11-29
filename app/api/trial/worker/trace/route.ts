import { TRIAL_TRACE_MAX_BYTES, trialWorkerTraceIn } from "@/contracts/trial";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { acceptWorkerTrace } from "@/lib/trial/repo-trace";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// /try С1: шаги задания (вызовы моделей) в конце или при сбое → generation_runs/steps (pipeline `try-etazhi`), номер — в trial_jobs.trace_seq.
// Ключи и base64 вырезаются ещё раз здесь (`lib/trial/trace-scrub.ts`). Повтор той же аренды — тот же номер, 200 `repeated`.
export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, trialWorkerTraceIn, TRIAL_TRACE_MAX_BYTES);
  if (body instanceof Response) return body;
  const r = await acceptWorkerTrace(body);
  return r.ok ? trialJson({ ok: true, seq: r.seq, repeated: r.repeated }) : fail(r.status, r.error);
}
