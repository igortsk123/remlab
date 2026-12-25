// POST /api/admin/partners/{id}/package — новый размер пакета партнёра (кадр 8б): { size, lowMail, vid, invoiceId?, contractNo?, contractDate? }.
// В журнал идёт разница с уже выданным (через `topup()`); `vid` — paid / test / comp, обязателен, когда размер растёт; `invoiceId` — какой счёт зачесть
// (любой счёт партнёра, в том числе отменённый); меньше выданного — 409 below_issued; повтор того же размера ничего не добавляет.

import { isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { setPackage } from "@/lib/admin/package";
import { NO_STORE, failResponse, notFound, readJson, serverError } from "@/lib/admin/http";

export const dynamic = "force-dynamic";

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const { id } = await ctx.params;
  const b = await readJson(req);
  if (!b) return Response.json({ error: "bad_size" }, { status: 400, headers: NO_STORE });
  try {
    const r = await setPackage(id, typeof b.size === "number" ? b.size : NaN, b.lowMail !== false, { vid: b.vid, invoiceId: b.invoiceId, contractNo: b.contractNo, contractDate: b.contractDate }, b.dailyCap === undefined ? undefined : b.dailyCap === null ? null : typeof b.dailyCap === "number" ? b.dailyCap : NaN);
    return r.ok ? Response.json(r, { headers: NO_STORE }) : failResponse(r);
  } catch {
    return serverError();
  }
}
