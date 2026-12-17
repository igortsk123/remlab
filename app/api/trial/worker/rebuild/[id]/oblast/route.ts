import { workerGuard } from "@/lib/trial/auth";
import { fail, trialJson, validId } from "@/lib/trial/http";
import { leasedOblastInput } from "@/lib/trial/repo-dorabotka-worker";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// «Поправить рамкой» (Z44 К10): данные правки для воркера ТОЛЬКО под текущей арендой строки `oblast` (`id` — id строки очереди): план показанной версии,
// рамки, прежние правки с журналом. Аренда — в заголовках X-Trial-Attempt и X-Trial-Lease (в адрес токен не кладём). 409 — аренды нет;
// 410 `plan_missing` — плана показанной версии нет на томе (воркер закрывает правку кодом `sbor`).
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const { id } = await ctx.params;
  const attempt = Number(req.headers.get("x-trial-attempt"));
  const leaseToken = req.headers.get("x-trial-lease") ?? "";
  if (!validId(id) || !Number.isInteger(attempt) || attempt < 1 || !leaseToken) return fail(400, "bad_request");
  const r = await leasedOblastInput({ id, attempt, leaseToken });
  if (r === "lease_lost") return fail(409, r);
  if (r === "plan_missing") return fail(410, r);
  return trialJson(r);
}
