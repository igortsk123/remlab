// GET /api/admin/views?q=&action=&page= — «Журнал просмотров» (кадр 9): кто и когда смотрел ссылки и ключи загрузок. Только владелец, иначе 404.

import { isAdminRequest } from "@/lib/admin/session";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { listJournal } from "@/lib/admin/card";
import { parseJournal } from "@/lib/admin/card-view";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  try {
    return Response.json(await listJournal(parseJournal(new URL(req.url).searchParams)), { headers: NO_STORE });
  } catch {
    return serverError();
  }
}
