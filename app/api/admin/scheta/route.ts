// «Админ → Счета» (макет r7 № 2, вариант Б): кто что заказал и что оплачено. GET `?filter=open|paid|all` (по умолчанию «ждут оплаты»).
// Оплату проводит `POST /api/admin/partners/<id>/nachisleniya` (`action: "paid"`). Только владелец; иначе 404.

import { isAdminRequest } from "@/lib/admin/session";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { listInvoices, type InvoiceFilter } from "@/lib/admin/nachisleniya";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const f = new URL(req.url).searchParams.get("filter");
  const filter: InvoiceFilter = f === "paid" || f === "all" ? f : "open";
  try {
    return Response.json(await listInvoices(filter), { headers: NO_STORE });
  } catch {
    return serverError();
  }
}
