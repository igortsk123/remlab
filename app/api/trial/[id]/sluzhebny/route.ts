import { guard } from "@/lib/ratelimit/http";
import { TRIAL_HEADERS } from "@/lib/trial/config";
import { editKeyParam } from "@/lib/trial/edit-key";
import { fail } from "@/lib/trial/http";
import { jobView } from "@/lib/trial/repo-public";
import { sluzhebnyTarget } from "@/lib/trial/sluzhebny";
import { openTrialId } from "@/lib/trial/open-id";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Кнопка «Служебный режим» (TG 2363, `lib/trial/sluzhebny.ts`): 302 на страницу проверки владельца с серверным ключом. Ключ нигде не пишется;
// заголовки ответа — как у прочих ручек пробы (no-store, no-referrer: ключ не уходит в Referer). Выключатель выкл, ключа на сервере нет, задание
// не найдено или не путём Этажей — 404, как у прочих.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  const target = (await openTrialId(id)) ? sluzhebnyTarget(id, editKeyParam(req)) : null;
  if (!target) return fail(404, "not_found");
  const v = await jobView(id);
  if (!v || v === "expired" || v.reader !== "etazhi") return fail(404, "not_found");
  return new Response(null, { status: 302, headers: { ...TRIAL_HEADERS, Location: target } });
}
