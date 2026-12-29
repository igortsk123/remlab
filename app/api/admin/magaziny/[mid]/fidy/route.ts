// GET /api/admin/magaziny/[mid]/fidy — фиды магазина: забор, итог, карантин, история «принято» за 30 дней (Z177-n59a). Только владелец; иначе 404.

import { isAdminRequest } from "@/lib/admin/session";
import { notFound } from "@/lib/admin/http";
import { handleFidy } from "@/lib/admin/magaziny/handlers";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ mid: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  return handleFidy(req, (await params).mid);
}
