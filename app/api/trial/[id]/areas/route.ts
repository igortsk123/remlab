import { trialAreasIn } from "@/contracts/trial";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { etazhiClosed, fail, parseBody, trialJson } from "@/lib/trial/http";
import { answerAreas } from "@/lib/trial/repo-ask";
import { openTrialId } from "@/lib/trial/open-id";
import { editorGate } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Числа человека («Спросить площади», план try-ploshchadi-01): со страницы ожидания (экраны а/б/в) или с результата (плашка «Уточнить»).
// Ключ правки `k` — из ссылки владельца листа. 202 — принято (числа ушли в пересчёт по кэшу, без нового платного чтения) или «пропустил»;
// 409 `check_figures` + `doubt` — «проверьте цифры» (повтор с `force: true` принимает); 403 — нет права; 400/422 — пусто / число вне пределов;
// 409 `busy` / 429 `rebuild_limit` — как у размеров текстом. Сами числа не журналируются.
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const closed = etazhiClosed(); // T-try-etazhi-1: путь Этажей этих пересборок не ведёт — закрыто явно, не молча старым путём
  if (closed) return closed;
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!(await openTrialId(id))) return fail(404, "not_found");
  const denied = await editorGate(req, id);                         // Z177: права сотрудника при каждом обращении (TRY_LOGIN=1; иначе ничего)
  if (denied) return denied;
  const body = await parseBody(req, trialAreasIn, 8 * 1024);
  if (body instanceof Response) return body;
  const r = await answerAreas(id, body);
  if (!r.ok) return r.doubt ? trialJson({ ok: false, error: r.error, doubt: r.doubt }, r.status) : fail(r.status, r.error);
  return trialJson({ ok: true, state: r.state, repeated: r.repeated }, 202);
}
