// POST /api/admin/magaziny/[mid]/tovary/[id]/otmetka {action: proveren|brak|ne_brak} — отметка владельца о проверке товара (Z177-n59е/л). Только владелец; остальным 404.

import { isAdminRequest } from "@/lib/admin/session";
import { notFound } from "@/lib/admin/http";
import { handleOtmetka, safeDecode } from "@/lib/admin/magaziny/handlers";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ mid: string; id: string }> };

export async function POST(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const p = await params;
  return handleOtmetka(req, p.mid, safeDecode(p.id));
}
