// «Админ → Счета» (макет r7 № 2, вариант Б): кто что заказал и что оплачено. GET `?filter=open|paid|all` (по умолчанию «ждут оплаты»), `&partner=<id партнёра>` — только его счета.
// Оплату проводит `POST /api/admin/partners/<id>/nachisleniya` (`action: "paid"`). Только владелец; иначе 404.

import { isAdminRequest } from "@/lib/admin/session";
import { guard } from "@/lib/ratelimit/http";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { listInvoices, type InvoiceFilter } from "@/lib/admin/nachisleniya";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  const f = new URL(req.url).searchParams.get("filter");
  const filter: InvoiceFilter = f === "paid" || f === "all" ? f : "open";
  // `?partner=<id>` — счета одного партнёра (вкладка «Счета» на его странице); пустое значение = все; слишком длинное — 400
  const pr = new URL(req.url).searchParams.get("partner")?.trim() ?? "";
  if (pr.length > 64) return Response.json({ error: "bad_partner" }, { status: 400, headers: NO_STORE });
  try {
    return Response.json(await listInvoices(filter, pr === "" ? null : pr), { headers: NO_STORE });
  } catch {
    return serverError();
  }
}
