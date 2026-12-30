// GET /api/admin/uploads?q=&status=&partner=&act=&period=&page= — «Все загрузки» (кадр 5): страница списка, счётчики, фильтры.
// Только владелец, вошедший в «Админ»; иначе «нет такой» (404).

import { isAdminRequest } from "@/lib/admin/session";
import { isOwnerRequest } from "@/lib/admin/owner";
import { tourOrigin } from "@/lib/http/origin";
import { listUploads } from "@/lib/admin/uploads";
import { parseQuery } from "@/lib/admin/uploads-view";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  try {
    return Response.json(await listUploads(parseQuery(new URL(req.url).searchParams), { owner: isOwnerRequest(req), origin: tourOrigin(req) }), { headers: NO_STORE });
  } catch {
    return serverError();
  }
}
