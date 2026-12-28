import { z } from "zod";
import { trialNekorrektnaIn } from "@/contracts/trial-nekorrektna";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { sozdatAgentu } from "@/lib/trial/repo-nekorrektna";
import { openTrialId } from "@/lib/trial/open-id";
import { editorGate } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const anyObject = z.record(z.string(), z.unknown());
const KEY = /^[A-Za-z0-9_-]{22}$/;

/** «Планировка некорректна» (Z44, К13): после «Да» случай со всеми переделками уходит в лог. Право — ключ правки агента `k` в теле (как у `dorabotka`).
 *  Ответы: 200 `{ok, repeated, nekorrektna: true}` (повтор — `repeated: true`, второй записи нет); 403 `forbidden`; 404; 409 `ne_ischerpano` (правки ещё есть) |
 *  `idet_pravka` | `uzhe_podtverzhdeno`; 410; 422 `bad_request` (лишние поля, плохой `request_id`); 500 `zapis_ne_udalas` (диск; «Да» можно повторить).
 *  Выключено (`TRIAL_DORABOTKA`) — 404. */
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!(await openTrialId(id))) return fail(404, "not_found");
  const denied = await editorGate(req, id);                         // Z177: права сотрудника при каждом обращении (TRY_LOGIN=1; иначе ничего)
  if (denied) return denied;
  const raw = await parseBody(req, anyObject, 4 * 1024);
  if (raw instanceof Response) return raw;
  if (typeof raw.k !== "string" || !KEY.test(raw.k)) return fail(403, "forbidden");
  const body = trialNekorrektnaIn.safeParse(raw);
  if (!body.success) return fail(422, "bad_request");
  const r = await sozdatAgentu(id, body.data);
  if (!r.ok) return fail(r.status, r.error);
  return trialJson({ ok: true, repeated: r.repeated, nekorrektna: true });
}
