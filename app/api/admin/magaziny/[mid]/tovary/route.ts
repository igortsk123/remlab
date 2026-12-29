// GET /api/admin/magaziny/[mid]/tovary?q=&fid=&nalichie=&sostoyanie=&page= — товары магазина, страница по 50 (Z177-n59a). Только владелец; иначе 404.

import { isAdminRequest } from "@/lib/admin/session";
import { notFound } from "@/lib/admin/http";
import { handleTovary } from "@/lib/admin/magaziny/handlers";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ mid: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  return handleTovary(req, (await params).mid);
}
