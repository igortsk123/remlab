import { trialClaimIn } from "@/contracts/trial";
import { isPartnerWorkerId, isReserveWorkerId } from "@/lib/partner-api/lane";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { workerBound, workerGuard, workerInstanceConflict, workerInstanceRequired, workerInstanceSec, workerSingleOn } from "@/lib/trial/auth";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { partnerRebuildsOn } from "@/lib/trial/rebuild-lane";
import { claimRebuild, rebuildFirst } from "@/lib/trial/repo-rebuild-worker";
import { claim, touchWorker, touchWorkerSingle } from "@/lib/trial/repo-worker";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Опрос воркера DEV (раз в 2 с): отметиться «жив» и забрать следующее задание (SKIP LOCKED, аренда 60 с).
// `paused: true` — воркер сам себя притормозил: только отметка, задание не берём.
// `rebuilds: true` — воркер умеет «Обустроить»: пересборка (агент ждёт на странице) идёт раньше новой загрузки, но пока загрузка ждёт —
// не больше `TRIAL_REBUILD_QUOTA` пересборок подряд (`rebuildFirst`). Ответ — `job` ИЛИ `rebuild`.
export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, trialClaimIn);
  if (body instanceof Response) return body;
  // Z101: именной токен — только со своим workerId; при TRIAL_WORKER_SINGLE=1 ещё и один живой экземпляр на id (второй — 409)
  const unbound = workerBound(req, body.workerId);
  if (unbound) return unbound;
  // Воркер партнёров (`lib/partner-api/lane.ts`): API выключен — «заданий нет», в список живых воркеров не пишем (как на origin/main);
  // включён — имя и очередь должны совпасть (`papi-…` ⇔ lane=partner), иначе /try счёл бы его своим или он взял бы чужое.
  // Z195-Э3: запасной исполнитель вне дома — имя `rezerv-…` ⇔ lane=reserve (всегда, не зависит от API партнёров); пересборок ему не отдаём, берёт только то, что дом не берёт (`lanePick`).
  const reserveLane = body.lane === "reserve";
  if (reserveLane !== isReserveWorkerId(body.workerId)) return fail(400, "worker_lane");
  const partnerLane = body.lane === "partner";
  if (partnerLane && !partnerApiOn()) return trialJson({ ok: true, job: null });
  if (partnerApiOn() && partnerLane !== isPartnerWorkerId(body.workerId)) return fail(400, "worker_lane");
  const pausedReason = body.paused ? body.pauseReason : undefined;
  if (workerSingleOn()) {
    if (!body.instance) return workerInstanceRequired();
    if (!(await touchWorkerSingle(body.workerId, body.instance, body.version, pausedReason, workerInstanceSec()))) return workerInstanceConflict();
  } else {
    await touchWorker(body.workerId, body.version, pausedReason);
  }
  if (body.paused) return trialJson({ ok: true, job: null });
  if (reserveLane) return trialJson({ ok: true, job: await claim(body.workerId, "reserve") });
  if (partnerLane) {
    // Z177 Д1: пересборки партнёрских заданий (правка агента, «Сохранить», «Подтвердить», рамка) — только за флагом `PARTNER_REBUILDS=1`; listing/reparse/furnish партнёру не отдаются
    if (partnerRebuildsOn() && body.rebuilds) {
      const rebuild = await claimRebuild(body.workerId, { edit: body.edit === true, fon: body.fon === true, oblast: body.oblast === true }, undefined, "partner");
      if (rebuild) return trialJson({ ok: true, job: null, rebuild });
    }
    return trialJson({ ok: true, job: await claim(body.workerId, "partner") });
  }
  if (!body.rebuilds) return trialJson({ ok: true, job: await claim(body.workerId) });
  const first = await rebuildFirst();
  // пересборки по тексту агента (Р2-текст), правки комнат (T-20261110-36) и «перечитать планировку» оператора (T-20261111-02) —
  // только воркеру, который их умеет
  const can = { listing: body.listing === true, edit: body.edit === true, reparse: body.reparse === true, fon: body.fon === true, oblast: body.oblast === true };
  if (first) {
    const rebuild = await claimRebuild(body.workerId, can);
    if (rebuild) return trialJson({ ok: true, job: null, rebuild });
  }
  const job = await claim(body.workerId);
  if (job || first) return trialJson({ ok: true, job });
  const rebuild = await claimRebuild(body.workerId, can);
  return trialJson({ ok: true, job: null, rebuild });
}
