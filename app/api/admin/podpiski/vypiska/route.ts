// «Админ → Подписки → Выписка банка»: тело запроса — сам файл выписки 1С (kl_to_1c, Windows-1251), не больше 5 МБ.
// Ответ — счётчики: всего, повторы (уже были — второй раз не зачисляются), совпало, ждём доплату, разобрать, чужой получатель, письма клиентам.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { NO_STORE, notFound, serverError } from "@/lib/admin/http";
import { nastrojkiScheta } from "@/lib/partner/schet";
import { importStatement } from "@/lib/subscription/repo-pay";

export const dynamic = "force-dynamic";
const MAX_BYTES = 5 * 1024 * 1024;

export async function POST(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const declared = Number(req.headers.get("content-length") ?? "0");
  if (declared > MAX_BYTES) return Response.json({ error: "too_big" }, { status: 413, headers: NO_STORE });
  try {
    const bytes = new Uint8Array(await req.arrayBuffer());
    if (bytes.length === 0) return Response.json({ error: "empty" }, { status: 400, headers: NO_STORE });
    if (bytes.length > MAX_BYTES) return Response.json({ error: "too_big" }, { status: 413, headers: NO_STORE });
    const r = await importStatement(bytes, { ourInn: nastrojkiScheta().prodavec.inn, actor: adminActorOfRequest(req) });
    return Response.json({ ok: true, ...r }, { headers: NO_STORE });
  } catch (e) {
    if (e instanceof Error && e.message === "not_1c") return Response.json({ error: "not_1c" }, { status: 400, headers: NO_STORE });
    return serverError();
  }
}
