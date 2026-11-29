import { Readable } from "node:stream";
import { guard } from "@/lib/ratelimit/http";
import { TRIAL_HEADERS, trialDir } from "@/lib/trial/config";
import { fail, validId } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { uluchshRow } from "@/lib/trial/repo-uluchsh";
import { openUluchsh } from "@/lib/trial/uluchsh-store";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Картинка улучшенного листа (/try С3) в окне Э2 — WEBP, который нарисовал улучшатель (и при «не вышло» — что нарисовано). ТОЛЬКО по ссылке
// владельца (`?o=`); без него — 404. SVG в браузер не уходит никогда: на томе только WEBP. Песочница, как у листа (`tour-source.ts`).
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  const r = await uluchshRow(id);
  if (!r?.path) return fail(404, "not_found");
  const f = await openUluchsh(trialDir(), r.path);
  if (!f) return fail(410, "deleted");
  const body = Readable.toWeb(f.handle.createReadStream()) as unknown as ReadableStream<Uint8Array>;
  return new Response(body, { headers: {
    ...TRIAL_HEADERS,
    "Content-Type": "image/webp",
    "Content-Length": String(f.size),
    "Content-Disposition": "inline",
    "X-Content-Type-Options": "nosniff",
    "X-Robots-Tag": "noindex, nofollow",
    "Content-Security-Policy": "sandbox; default-src 'none'; img-src 'self'; style-src 'unsafe-inline'",
  } });
}
