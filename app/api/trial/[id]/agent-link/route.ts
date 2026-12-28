import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { agentActorOfRequest } from "@/lib/trial/agent-actor";
import { agentLinkOf } from "@/lib/trial/agent-link";
import { tryLoginOn } from "@/lib/trial/agent-switch";
import { fail, trialJson } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Z177 · зона Г. «Открыть редактор» из кабинета: вошедший сотрудник получает ссылку СВОЕГО задания `/try/<id>?k=…` (ключ правки хранится зашифрованным, `key-box.ts`).
// Не по ключу `k`, а по сессии кабинета — поэтому ручка стоит ВНЕ списка «нужен k»; права — `agent-link.ts:mayEdit` (админ — любое задание компании, агент — своё,
// бухгалтер — нет, чужая компания — «нет такого»). Выключено (`TRY_LOGIN` не 1) — 404, как будто ручки нет. Ключ не пишется ни в журнал, ни в события.
// Ответы: 200 `{ok,url}` · 401 нет входа · 403 нет права · 404 нет такого · 409 `not_editable` (канал api) / `not_saved` (ключ не сохранён) · 410 снято/срок · 503 `keys_not_configured`.
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!tryLoginOn()) return fail(404, "not_found");
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const actor = await agentActorOfRequest(req);
  if (!actor) return fail(401, "login_required");
  const { id } = await ctx.params;
  const r = await agentLinkOf(id, actor);
  if (!r.ok) return fail(r.status, r.error);
  return trialJson({ ok: true, url: r.url });
}
