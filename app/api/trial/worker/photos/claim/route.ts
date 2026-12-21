import { autoClaimIn } from "@/contracts/trial-auto-photos";
import { workerBatchHeld, workerBound, workerGuard, workerInstanceConflict, workerInstanceRequired, workerSingleOn } from "@/lib/trial/auth";
import { autoBatchHolder, claimAutoBatch } from "@/lib/trial/auto-photos-lease";
import { parseBody, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Автофото тура (T-20261112-115 Ф2): исполнитель DEV берёт партию «снять тур» под аренду. 200 `{batch: null}` — снимать нечего.
// Партия — тур (`tourPath`, открывать с Bearer воркера), версия данных, задачи по комнатам с вариантом и позами C1/C2.
// Z101: токен съёмщика — свой (`TRIAL_PHOTO_TOKENS`, scope `photos`), привязан к его постоянному id; при `TRIAL_WORKER_SINGLE=1` — один живой запуск на id:
// номер запуска (`instance`) пишется в партию, другой запуск того же id при живой аренде — 409 `worker_instance_conflict`, тот же запуск, не сдавший
// партию, — 409 `worker_batch_held`; выдача сериализована по id в транзакции (`claimAutoBatch`, Z101-Г) — две одновременные заявки выдают одну партию.
export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req, "photos");
  if (denied) return denied;
  const body = await parseBody(req, autoClaimIn);
  if (body instanceof Response) return body;
  const unbound = workerBound(req, body.workerId, process.env, "photos");     // именной токен — только со своим workerId
  if (unbound) return unbound;
  const single = workerSingleOn();
  if (single) {
    if (!body.instance) return workerInstanceRequired();
    const held = await autoBatchHolder(body.workerId);                         // прежний запуск ещё держит партию (аренда жива)
    if (held) return held.instance === body.instance ? workerBatchHeld() : workerInstanceConflict();
  }
  const batch = await claimAutoBatch(body.workerId, single, body.instance ?? null);
  // гонка: пока ждали замок, другой запуск того же id взял партию — это конфликт, а не «снимать нечего»
  if (single && !batch) {
    const held = await autoBatchHolder(body.workerId);
    if (held) return held.instance === body.instance ? workerBatchHeld() : workerInstanceConflict();
  }
  return trialJson({ ok: true, batch });
}
