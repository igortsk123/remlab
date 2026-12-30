// GET /api/usage/admin — отчёт владельца «Ссылки покупателей» (Z149 шаг 4; kontrakt-z.md § 6). Только владелец (вход «Админ»), иначе 404 — как у «Журнала просмотров».
// ?partner=<компания>&agent=<номер сотрудника>&from=ГГГГ-ММ-ДД&to=…&test=1 (считать и тестовые; по умолчанию без них)&limit=<строк таблицы, до 200>
// ?job=<номер задания> — карточка одной ссылки; хронологию визитов получает только владелец (isOwnerRequest), сотрудник Админа — свойства и числа (forStaff). Только чтение; покупатель анонимный: IP и sid в ответе нет.

import { isAdminRequest } from "@/lib/admin/session";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { guard } from "@/lib/ratelimit/http";
import { isOwnerRequest } from "@/lib/admin/owner";
import { buildAdminUsage, buildLinkCard, forStaff, parseAdminParams } from "@/lib/usage/admin-report";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  const p = parseAdminParams(new URL(req.url).searchParams);
  if ("error" in p) return Response.json({ error: p.error }, { status: 400, headers: NO_STORE });
  try {
    if (p.job) {
      const card = await buildLinkCard(p.job);
      return card ? Response.json(isOwnerRequest(req) ? card : forStaff(card), { headers: NO_STORE }) : Response.json({ error: "not_found" }, { status: 404, headers: NO_STORE });
    }
    return Response.json(await buildAdminUsage(p), { headers: NO_STORE });
  } catch {
    return serverError();
  }
}
