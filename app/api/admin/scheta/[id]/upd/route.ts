// «УПД к счёту» в «Админ → Счета» (Z139, макет z139/maket-3). Только владелец, вошедший в «Админ»; иначе «нет такой» (404). В ЭДО ничего не уходит.
//  GET  — окно: предложенные номер и дата, строка услуги, проверка реквизитов (чего не хватает у продавца и покупателя), прежние выгрузки.
//  POST `{ nomer?, data?, format: "xml" | "pdf" }` — скачать файл (XML ФНС 5.03 в windows-1251 или PDF); запись в журнал выгрузок.
// Ошибки: 404 `not_found`, 409 `not_paid` (счёт не оплачен), 400 `bad_no` / `bad_date` / `bad_format`, 409 `not_ready` + `missing` (реквизитов не хватает).

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { updBuild, updPreview, type UpdFail } from "@/lib/admin/upd";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";

export const dynamic = "force-dynamic";

const STATUS: Record<UpdFail["error"], number> = { not_found: 404, not_paid: 409, bad_no: 400, bad_date: 400, bad_format: 400, not_ready: 409 };
const fail = (f: UpdFail): Response => Response.json({ error: f.error, ...(f.missing ? { missing: f.missing } : {}) }, { status: STATUS[f.error], headers: NO_STORE });

type Ctx = { params: Promise<{ id: string }> };
const idOf = async (c: Ctx): Promise<number> => Number((await c.params).id);

export async function GET(req: Request, ctx: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  try {
    const r = await updPreview(await idOf(ctx));
    return r.ok ? Response.json(r, { headers: NO_STORE }) : fail(r);
  } catch {
    return serverError();
  }
}

export async function POST(req: Request, ctx: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const b = await readJson(req);
  if (!b) return Response.json({ error: "bad_format" }, { status: 400, headers: NO_STORE });
  try {
    const r = await updBuild(await idOf(ctx), { nomer: b.nomer, data: b.data, format: b.format }, adminActorOfRequest(req));
    if (!r.ok) return fail(r);
    return new Response(new Uint8Array(r.bajty), {
      headers: { "Content-Type": r.tip, "Content-Disposition": `attachment; filename="${r.imya}"`, "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" },
    });
  } catch {
    return serverError();
  }
}
