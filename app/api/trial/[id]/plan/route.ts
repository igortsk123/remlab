import { Readable } from "node:stream";
import { guard } from "@/lib/ratelimit/http";
import { TRIAL_HEADERS } from "@/lib/trial/config";
import { fail, validId } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { readPlan } from "@/lib/trial/repo-plan";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Плоский план Этажей (plan.v1) для просмотрщика Planwalk («Посмотреть в 3D» на странице итога Э4, С1). ТОЛЬКО по ссылке владельца: верный `?o=`
// (`lib/trial/owner-key.ts`, ADR-0418); без него, без задания или без плана — 404 как «нет такого». Просмотрщик берёт его по `?plan=<этот адрес>`.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  const f = await readPlan(id);
  if (!f) return fail(404, "not_found");
  const body = Readable.toWeb(f.handle.createReadStream()) as unknown as ReadableStream<Uint8Array>;
  return new Response(body, { headers: {
    ...TRIAL_HEADERS, "Content-Type": "application/json; charset=utf-8", "Content-Length": String(f.size),
    "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex, nofollow",
  } });
}
