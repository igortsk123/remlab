import { guard } from "@/lib/ratelimit/http";
import { fail, validId } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { sourceRow } from "@/lib/trial/repo-source";
import { ownerSheetResponse } from "@/lib/trial/tour-source";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Лист человека на странице итога Э4 (план try-skvoznoy-02, С1): крупно слева и на весь экран с увеличением. ТОЛЬКО по ссылке владельца — верный `?o=`
// (ADR-0418: исходник не видят покупатель и демо-гости); без него — 404 как «нет такого». Исходный файл-картинка, иначе превью (`tour-source.ts`).
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  return ownerSheetResponse(await sourceRow(id));
}
