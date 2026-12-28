// «Пределы API» партнёра в админке (Z139). GET — свои значения, действующие, умолчания, сколько ключей уже действует.
// POST `{ concurrent, keys, rate10 }` — сохранить: число или `null` («по умолчанию»; у порога «за 10 минут» — «выключен»).
// Только владелец, вошедший в «Админ»; иначе «нет такой» (404). Ошибки: 400 `bad_value`, 404 `not_found`.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { predelyInfo, setPredely, type PredelyFail } from "@/lib/admin/predely";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";

export const dynamic = "force-dynamic";

const STATUS: Record<PredelyFail["error"], number> = { not_found: 404, bad_value: 400 };
const fail = (f: PredelyFail): Response => Response.json({ error: f.error }, { status: STATUS[f.error], headers: NO_STORE });

type Ctx = { params: Promise<{ id: string }> };

export async function GET(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  try {
    const r = await predelyInfo((await params).id);
    return r.ok ? Response.json(r, { headers: NO_STORE }) : fail(r);
  } catch {
    return serverError();
  }
}

export async function POST(req: Request, { params }: Ctx): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const b = await readJson(req);
  if (!b) return Response.json({ error: "bad_value" }, { status: 400, headers: NO_STORE });
  try {
    const r = await setPredely((await params).id, { concurrent: b.concurrent, keys: b.keys, rate10: b.rate10 }, adminActorOfRequest(req));
    return r.ok ? Response.json(r, { headers: NO_STORE }) : fail(r);
  } catch {
    return serverError();
  }
}
