// /api/admin/partners/{id}/dogovor/{scanId} — одна загрузка договора (Z179). Только владелец («Админ»), иначе 404.
//   GET  — скачать сам файл (убранный — 404).
//   POST — { action: "podstavit", polya: ["nomer", …], podtverdil?: true } | { action: "otklonit" } | { action: "ubrat" }.
// «Подставить» пишет в карточку только отмеченные поля и только после этого нажатия; подпись не видна — нужен явный `podtverdil`.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";
import { fayl, otklonit, podstavit, ubratFajl } from "@/lib/partner/dogovor-repo";
import { dogovorFail } from "@/lib/partner/dogovor-http";

export const dynamic = "force-dynamic";

const num = (s: string): number | null => (/^\d{1,12}$/.test(s) ? Number(s) : null);

export async function GET(req: Request, ctx: { params: Promise<{ id: string; scanId: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const { id, scanId } = await ctx.params;
  const n = num(scanId);
  if (n === null) return dogovorFail("scan_not_found");
  try {
    const f = await fayl(id, n);
    if (!f) return dogovorFail("no_file");
    return new Response(new Uint8Array(f.body), {
      headers: {
        ...NO_STORE, "Content-Type": f.mime, "X-Content-Type-Options": "nosniff", "Content-Length": String(f.body.length),
        "Content-Disposition": `attachment; filename*=UTF-8''${encodeURIComponent(f.name)}`,
      },
    });
  } catch {
    return serverError();
  }
}

export async function POST(req: Request, ctx: { params: Promise<{ id: string; scanId: string }> }): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return Response.json({ error: "forbidden" }, { status: 403, headers: NO_STORE });
  const { id, scanId } = await ctx.params;
  const n = num(scanId);
  if (n === null) return dogovorFail("scan_not_found");
  const b = await readJson(req);
  if (!b) return dogovorFail("bad_pole");
  const actor = adminActorOfRequest(req);
  try {
    const r =
      b.action === "podstavit" ? await podstavit(id, n, b.polya, { actor, podtverdil: b.podtverdil === true })
      : b.action === "otklonit" ? await otklonit(id, n, actor)
      : b.action === "ubrat" ? await ubratFajl(id, n, actor)
      : null;
    if (!r) return dogovorFail("bad_pole");
    return r.ok ? Response.json(r, { headers: NO_STORE }) : dogovorFail(r.error);
  } catch {
    return serverError();
  }
}
