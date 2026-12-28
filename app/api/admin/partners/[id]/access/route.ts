// «Вход в кабинет» партнёра в админке. GET — телефон, подключён ли бот, выдан ли постоянный код.
// POST `{ action: "phone", phone }` — поставить/сменить телефон (пустой — убрать); `{ action: "code" }` — выдать новый постоянный код (виден один раз).
// Только владелец, вошедший в «Админ»; иначе «нет такой» (404).

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { accessInfo, issueAccessCode, setAccessPhone, type AccessFail } from "@/lib/admin/login-access";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";

export const dynamic = "force-dynamic";

const STATUS: Record<AccessFail["error"], number> = { not_found: 404, bad_phone: 400, phone_taken: 409, no_phone: 409, no_key: 500 };
const fail = (f: AccessFail): Response => Response.json({ error: f.error }, { status: STATUS[f.error], headers: NO_STORE });

type Ctx = { params: Promise<{ id: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  try {
    const r = await accessInfo((await params).id);
    return r.ok ? Response.json(r, { headers: NO_STORE }) : fail(r);
  } catch {
    return serverError();
  }
}

export async function POST(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const b = await readJson(req);
  if (!b) return Response.json({ error: "bad_phone" }, { status: 400, headers: NO_STORE });
  const id = (await params).id;
  try {
    if (b.action === "phone") {
      const r = await setAccessPhone(id, typeof b.phone === "string" ? b.phone : "", adminActorOfRequest(req));
      if (!r.ok) return fail(r);
      return Response.json(await accessInfo(id), { headers: NO_STORE });
    }
    if (b.action === "code") {
      const r = await issueAccessCode(id, adminActorOfRequest(req));
      return r.ok ? Response.json({ ok: true, code: r.code }, { headers: NO_STORE }) : fail(r);
    }
    return Response.json({ error: "bad_phone" }, { status: 400, headers: NO_STORE });
  } catch {
    return serverError();
  }
}
