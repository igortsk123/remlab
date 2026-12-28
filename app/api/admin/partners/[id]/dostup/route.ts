// «Остановить доступ» / «Вернуть» партнёра в «Админ» (макет r7 № 3): POST `{ stopped: true, reason }` или `{ stopped: false }`. Причина при остановке обязательна (3–200 знаков, для журнала).
// Остановленный не входит в кабинет и не принимает новые планировки; готовое по API читает до конца срока, туры покупателей остаются. Только владелец; иначе 404.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";
import { setAccess } from "@/lib/admin/nachisleniya";
import { nachFail } from "@/lib/admin/nachisleniya-http";

export const dynamic = "force-dynamic";

type Ctx = { params: Promise<{ id: string }> };

export async function POST(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const b = await readJson(req);
  if (!b) return Response.json({ error: "bad_state" }, { status: 400, headers: NO_STORE });
  try {
    const r = await setAccess((await params).id, b.stopped, b.reason, adminActorOfRequest(req));
    return r.ok ? Response.json(r, { headers: NO_STORE }) : nachFail(r);
  } catch {
    return serverError();
  }
}
