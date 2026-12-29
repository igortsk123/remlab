// GET /api/admin/magaziny/[mid]/tovary/[id] — карточка товара: характеристики, путь в 3D, стили, наличие (Z177-n59a). id = `<mid>_<external_id>`. Только владелец; иначе 404.

import { isAdminRequest } from "@/lib/admin/session";
import { notFound } from "@/lib/admin/http";
import { handleKarta, safeDecode } from "@/lib/admin/magaziny/handlers";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ mid: string; id: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const p = await params;
  return handleKarta(req, p.mid, safeDecode(p.id));
}
