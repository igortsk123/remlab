// GET /api/admin/uploads/export?… — «Выгрузить в Excel» (кадр 5): те же фильтры, что у списка, файл CSV (UTF-8, «;»). Только владелец.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { exportUploads } from "@/lib/admin/uploads";
import { parseQuery } from "@/lib/admin/uploads-view";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "adminExport");   // тяжёлая выгрузка — свой, тесный потолок (Z130 №9)
  if (limited) return limited;
  try {
    const { csv } = await exportUploads(parseQuery(new URL(req.url).searchParams), adminActorOfRequest(req));
    const day = new Date().toISOString().slice(0, 10);
    return new Response(csv, {
      headers: { ...NO_STORE, "Content-Type": "text/csv; charset=utf-8", "Content-Disposition": `attachment; filename="zagruzki-${day}.csv"` },
    });
  } catch {
    return serverError();
  }
}
