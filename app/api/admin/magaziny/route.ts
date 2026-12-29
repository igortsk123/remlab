// GET /api/admin/magaziny — «Каталог → Магазины»: плитки (товаров, в 3D, требуют внимания) и список магазинов из снимка (Z177-n59a). Только владелец; иначе 404.

import { handleMagaziny } from "@/lib/admin/magaziny/handlers";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  return handleMagaziny(req);
}
