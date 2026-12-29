// GET /api/admin/magaziny/[mid]/tovary.csv?… — те же фильтры, что у списка, файл CSV (UTF-8 с BOM, «;»; до 50 000 строк). Только владелец; иначе 404.

import { handleTovary } from "@/lib/admin/magaziny/handlers";
import { isAdminRequest } from "@/lib/admin/session";
import { notFound } from "@/lib/admin/http";
import { guard } from "@/lib/ratelimit/http";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ mid: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "adminExport");   // тяжёлая выгрузка — свой, тесный потолок, как у «Все загрузки → Excel»
  if (limited) return limited;
  return handleTovary(req, (await params).mid, {}, true);
}
