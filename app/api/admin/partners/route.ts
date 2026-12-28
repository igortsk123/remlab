// GET /api/admin/partners — список партнёров с остатком (кадр 8); POST — новый партнёр (кадр 8в: название, почта, размер пакета, письмо при 15 %).
// Только владелец, вошедший в «Админ»; иначе «нет такой» (404), без намёка, что ручка есть.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { listPartners } from "@/lib/admin/partners";
import { createPartner } from "@/lib/admin/package";
import { NO_STORE, failResponse, notFound, readJson, serverError } from "@/lib/admin/http";

export const dynamic = "force-dynamic";

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  try {
    return Response.json({ partners: await listPartners() }, { headers: NO_STORE });
  } catch {
    return serverError();
  }
}

export async function POST(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const b = await readJson(req);
  if (!b) return Response.json({ error: "bad_size" }, { status: 400, headers: NO_STORE });
  try {
    const r = await createPartner({
      name: typeof b.name === "string" ? b.name : "",
      email: typeof b.email === "string" ? b.email : "",
      phone: typeof b.phone === "string" ? b.phone : "",
      size: typeof b.size === "number" ? b.size : NaN,
      lowMail: b.lowMail !== false,
      vid: b.vid,
    }, adminActorOfRequest(req));
    return r.ok ? Response.json(r, { status: 201, headers: NO_STORE }) : failResponse(r);
  } catch {
    return serverError();
  }
}
