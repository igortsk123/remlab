import { z } from "zod";
import { trialDorabotkaDeloIn, trialDorabotkaIn } from "@/contracts/trial-dorabotka";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { askDorabotka, decideDorabotka } from "@/lib/trial/repo-dorabotka";
import { openTrialId } from "@/lib/trial/open-id";
import { editorGate } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const anyObject = z.record(z.string(), z.unknown());
const KEY = /^[A-Za-z0-9_-]{22}$/;

/** «Поправить рамкой» (Z44, К4): `POST` с `delo` — «принять / вернуть / отменить», без `delo` — «На доработку». Право — ключ правки агента `k` в теле
 *  (у покупателя ключа нет). Ответы: 202 поставлено, 200 повтор или решение; 403 `forbidden` (нет/чужой ключ) и `zakryto` (после «Подтвердить планировку»);
 *  `delo: "vybrat"` + `nomer_versii` 0|1|2 (К4б, листалка) — выбрать версию плана текущей (ответ с `dorabotka.versii`);
 *  404; 409 `busy` | `stale` | `not_ready` | `idet_pravka` | `uzhe_podtverzhdeno` (выбор версии); 410; 422 `bad_request` (тело не по контракту: текст > 1000, рамок > 5 …); 429 `limit`. Выключено — 404. */
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!(await openTrialId(id))) return fail(404, "not_found");
  const denied = await editorGate(req, id);                         // Z177: права сотрудника при каждом обращении (TRY_LOGIN=1; иначе ничего)
  if (denied) return denied;
  const raw = await parseBody(req, anyObject, 16 * 1024);
  if (raw instanceof Response) return raw;
  if (typeof raw.k !== "string" || !KEY.test(raw.k)) return fail(403, "forbidden");
  const decision = "delo" in raw;
  const ask = decision ? null : trialDorabotkaIn.safeParse(raw);
  const delo = decision ? trialDorabotkaDeloIn.safeParse(raw) : null;
  let r;
  if (delo) {
    if (!delo.success) return fail(422, "bad_request");
    r = await decideDorabotka(id, delo.data);
  } else {
    if (!ask?.success) return fail(422, "bad_request");
    r = await askDorabotka(id, ask.data);
  }
  if (!r.ok) return trialJson({ ok: false, error: r.error, ...(r.version !== undefined ? { version: r.version } : {}) }, r.status);
  return trialJson({ ok: true, repeated: r.repeated, nomer: r.nomer, dorabotka: r.dorabotka }, !decision && !r.repeated ? 202 : 200);
}
