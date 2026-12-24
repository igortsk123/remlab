import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { seenOf } from "@/lib/trial/access-log";
import { isAdmin, revealAgentLink } from "@/lib/trial/admin";
import { fail, trialJson, validId } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Админ: ссылка агента одного задания (T-20261223-admin-klyuchi, план п. 2): ключ правки расшифровывается только здесь, по кнопке.
// Каждый вызов по существующему заданию — строка `key_view` в журнале (IP и браузер админа). POST — чтобы ссылку не взял кэш или предзагрузка.
// 404 — не админ / нет задания; 409 `not_saved` — ключ не сохранялся; 410 `gone` — задание истекло; 503 `no_secret` — нет секрета шифра.
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "admin");
  if (limited) return limited;
  if (!isAdmin(req.headers)) return fail(404, "not_found");
  const { id } = await ctx.params;
  if (!validId(id)) return fail(404, "not_found");
  try {
    const r = await revealAgentLink(id, seenOf(req.headers));
    if (!r.ok) return fail(r.status, r.error);
    return trialJson({ id, agentUrl: r.agentUrl });
  } catch {
    return fail(500, "internal");
  }
}
