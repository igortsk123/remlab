import { guard } from "@/lib/ratelimit/http";
import { trialDir, TRIAL_HEADERS } from "@/lib/trial/config";
import { readAskSheet } from "@/lib/trial/ask-store";
import { fail } from "@/lib/trial/http";
import { openTrialId } from "@/lib/trial/open-id";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Лист для экрана вопроса про площади («Спросить площади», план try-ploshchadi-01): JPEG до 1100 px, который воркер приложил к вопросу.
// Доступ — по ссылке задания (как остальные чтения `/try/<id>`); нет листа — 404 (экран рисуется без картинки).
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!(await openTrialId(id))) return fail(404, "not_found");
  const jpg = await readAskSheet(trialDir(), id);
  if (!jpg) return fail(404, "not_found");
  return new Response(new Uint8Array(jpg), { headers: { ...TRIAL_HEADERS, "Content-Type": "image/jpeg", "Content-Length": String(jpg.length) } });
}
