import { trialKomnatyGoIn } from "@/contracts/trial";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { goKomnaty } from "@/lib/trial/repo-komnaty";
import { openTrialId } from "@/lib/trial/open-id";
import { editorGate } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// «Далее» на экране таблицы комнат (/try С1, Э2): ключ правки `k` из ссылки загрузившего + журнал правок руками (можно пусто).
// 202 — задание снова в очереди, воркер строит план с правками; повтор того же `request_id` — 202 `repeated`.
// 403 ключ не тот · 404 нет · 410 снято · 409 `not_waiting` · 422 правка не к строке таблицы. Числа не журналируются.
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!(await openTrialId(id))) return fail(404, "not_found");
  const denied = await editorGate(req, id);                         // Z177: права сотрудника при каждом обращении (TRY_LOGIN=1; иначе ничего)
  if (denied) return denied;
  const body = await parseBody(req, trialKomnatyGoIn, 64 * 1024);
  if (body instanceof Response) return body;
  const r = await goKomnaty(id, body);
  return r.ok ? trialJson({ ok: true, repeated: r.repeated }, 202) : fail(r.status, r.error);
}
