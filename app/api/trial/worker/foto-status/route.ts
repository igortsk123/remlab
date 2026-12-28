import { FOTO_STATUS_MAX_BYTES, workerFotoStatusIn } from "@/contracts/trial-foto";
import { workerGuard } from "@/lib/trial/auth";
import { readBundle } from "@/lib/trial/bundle";
import { trialDir } from "@/lib/trial/config";
import { applyWorkerFotoStatus } from "@/lib/trial/foto-actual";
import { fail, parseBody, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Z177 зона Е: воркер сообщает, что решил по фото комнат версии (заказал / отказал с кодом / сбой). Применяется только к ТЕКУЩЕЙ версии (`bundleSha` = хэш опубликованной);
// другая версия — 200 `applied:false` (воркеру повторять нечего: следующая версия сама пришлёт свой отчёт). Состояния «готово» воркер не шлёт — его определяет сайт (`roomPhotoStates`).
export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const body = await parseBody(req, workerFotoStatusIn, FOTO_STATUS_MAX_BYTES);
  if (body instanceof Response) return body;
  const r = await applyWorkerFotoStatus(body, (id, version) => readBundle(trialDir(), id, version));
  if (!r.applied && r.reason === "no_job") return fail(404, "not_found");
  return trialJson({ ok: true, ...r });
}
