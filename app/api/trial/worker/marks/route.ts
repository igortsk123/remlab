import { trialMarksAckIn } from "@/contracts/trial";
import { workerGuard } from "@/lib/trial/auth";
import { parseBody, trialJson } from "@/lib/trial/http";
import { ackMarks, unsyncedMarks } from "@/lib/trial/repo-marks";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Отметки владельца → журнал владельца на DEV (T-try-etazhi-1; Bearer воркера). GET — ещё не записанные (по порядку, до 20);
// POST {ids} — воркер записал их в журнал (`tools/floorplan/owner_marks.py`), строки помечаются; повтор безвреден.
export async function GET(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  return trialJson({ ok: true, marks: await unsyncedMarks() });
}

export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, trialMarksAckIn);
  if (body instanceof Response) return body;
  return trialJson({ ok: true, synced: await ackMarks(body.ids) });
}
