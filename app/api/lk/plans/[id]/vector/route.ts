// «Чертёж» готового задания в кабинете (макет r7 № 1): `?format=svg` — картинка (по умолчанию, `&download=1` — файлом), `?format=json` — те же данные, что у API.
// Только своё готовое задание: чужое и несуществующее — 404; не готово, снято или срок вышел — 409. Нет сессии — 401. Геометрия — та же, что отдаёт API партнёров.

import { actorFromRequest } from "@/lib/access/actor";
import { jobAccess } from "@/lib/access/jobs";
import { cabinetVector } from "@/lib/lk/vector";
import { validId } from "@/lib/trial/http";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

const NO_STORE = { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" };
const err = (status: number, error: string): Response => Response.json({ error }, { status, headers: NO_STORE });

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const p = await actorFromRequest(req);   // остановленной компании чертёж готового открыт до конца срока (Z134, ❓2)
  if (!p) return err(401, "unauthorized");
  const sp = new URL(req.url).searchParams;
  const format = sp.get("format") ?? "svg";
  if (format !== "svg" && format !== "json") return err(400, "bad_format");
  const { id } = await ctx.params;
  if (!validId(id)) return err(404, "not_found");
  const acc = await jobAccess(p, id, "view");   // агент видит чертёж только своего задания; чужое и чужой компании — 404/403
  if (!acc.ok) return err(acc.status, acc.error);
  const r = await cabinetVector(p.partnerId, id);
  if (r === "not_found") return err(404, "not_found");
  if (r === "not_ready") return err(409, "not_ready");
  if (r === "broken") return err(500, "internal");
  const name = `plan-${id}.${format}`;
  const disp = sp.get("download") === "1" ? "attachment" : "inline";
  if (format === "json") {
    return new Response(JSON.stringify(r.json), { status: 200, headers: { ...NO_STORE, "Content-Type": "application/json; charset=utf-8", "Content-Disposition": `${disp}; filename="${name}"` } });
  }
  return new Response(r.svg, { status: 200, headers: { ...NO_STORE, "Referrer-Policy": "no-referrer", "Content-Type": "image/svg+xml; charset=utf-8",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'", "Content-Disposition": `${disp}; filename="${name}"` } });
}
