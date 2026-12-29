// GET /api/admin/magaziny/[mid]/tovary?q=&fid=&nalichie=&sostoyanie=&page= — товары магазина, страница по 50 (Z177-n59a). Только владелец; иначе 404.

import { handleTovary } from "@/lib/admin/magaziny/handlers";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ mid: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  return handleTovary(req, (await params).mid);
}
