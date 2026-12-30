// GET /api/admin/uploads/export?… — «Выгрузить в Excel» (кадр 5): те же фильтры, что у списка, файл .xlsx (настоящий Excel: шапка, ширина колонок, даты, фильтр). Только владелец.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { isOwnerRequest } from "@/lib/admin/owner";
import { exportUploads } from "@/lib/admin/uploads";
import { XLSX_MIME } from "@/lib/admin/xlsx";
import { parseQuery } from "@/lib/admin/uploads-view";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "adminExport");   // тяжёлая выгрузка — свой, тесный потолок (Z130 №9)
  if (limited) return limited;
  try {
    const { xlsx } = await exportUploads(parseQuery(new URL(req.url).searchParams), adminActorOfRequest(req), { owner: isOwnerRequest(req) });
    const day = new Date().toISOString().slice(0, 10);
    return new Response(new Uint8Array(xlsx), {
      headers: { ...NO_STORE, "Content-Type": XLSX_MIME, "Content-Disposition": `attachment; filename="zagruzki-${day}.xlsx"` },
    });
  } catch {
    return serverError();
  }
}
