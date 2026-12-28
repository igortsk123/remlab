import { guard } from "@/lib/ratelimit/http";
import { tourAccess } from "@/lib/trial/buyer-gate";
import { TRIAL_HEADERS } from "@/lib/trial/config";
import { editKeyMatches, editKeyParam } from "@/lib/trial/edit-key";
import { fail } from "@/lib/trial/http";
import { planTitle } from "@/lib/trial/owner-check";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { planForWalk } from "@/lib/trial/plan-current";
import { latestBundle } from "@/lib/trial/repo-bundle";
import { readPlan } from "@/lib/trial/repo-plan";
import { openTrialId } from "@/lib/trial/open-id";
import { editorGate } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Плоский план Этажей (plan.v1) для просмотрщика Planwalk («Посмотреть в 3D» на странице итога Э4, С1). ТОЛЬКО по ссылке владельца: верный `?o=`
// (`lib/trial/owner-key.ts`, ADR-0418) ИЛИ ключ правки агента `?k=` этого задания (кнопка «Пройтись в 3D» в туре); без ключей, без задания или без плана —
// 404 как «нет такого», чужой `?k=` — 403. Просмотрщик берёт план по `?plan=<этот адрес>`.
// Верхнее `name` плана (у агента — английское описание квартиры, его просмотрщик ставит заголовком) подменяется при отдаче на «План квартиры»
// (`?lang=en` — «Apartment plan»; директор 29.11); имя и площадь каждой комнаты — из текущей версии данных тура на языке `?lang` (одно с 2D, `plan-current.ts`,
// T-try-brodilka-versiya); файл `<id>.plan.json` не меняется. План ≤ 2 млн знаков (`TRIAL_PLAN_MAX`) — читается целиком.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!(await openTrialId(id))) return fail(404, "not_found");
  const denied = await editorGate(req, id);                         // Z177: права сотрудника при каждом обращении (TRY_LOGIN=1; иначе ничего)
  if (denied) return denied;
  const viaTour = !isOwnerRequest(req);
  if (viaTour) {
    // кнопка «Пройтись в 3D» в туре агента (T-try-podbiraem, владелец TG 2368; директор 29.11): тот же план — по ключу правки `?k=` ЭТОГО задания
    // (проверка как у `edits`: хэш в базе, постоянное время). Нет ни `?o=`, ни `?k=` — 404 как прежде; `?k=` не подошёл — 403; нет задания — 404.
    const k = editKeyParam(req);
    if (k === null) return fail(404, "not_found");
    const a = await tourAccess(id);
    if (!a) return fail(404, "not_found");
    if (!editKeyMatches(k, a.keyHash)) return fail(403, "forbidden");
  }
  const f = await readPlan(id);
  if (!f) return fail(404, "not_found");
  let text: string;
  try {
    text = await f.handle.readFile({ encoding: "utf8" });
  } finally {
    await f.handle.close().catch(() => undefined);
  }
  const lang = new URL(req.url).searchParams.get("lang") === "en" ? "en" : "ru";
  // имена и площади комнат — из ТЕКУЩЕЙ версии данных тура, как в 2D (`plan-current.ts`); пакета ещё нет — план как лежит (только заголовок)
  // у владельца (`?o=`) 2D итога Э4 берёт площади из самого плана (`planFacts`), и 3D там — тот же план; текущая версия тура — для кнопки тура (`?k=`)
  const latest = viaTour ? await latestBundle(id).catch(() => "not_ready" as const) : "not_ready";
  const body = planForWalk(text, typeof latest === "object" ? latest.json : null, lang, planTitle(lang));
  return new Response(body, { headers: {
    ...TRIAL_HEADERS, "Content-Type": "application/json; charset=utf-8", "Content-Length": String(Buffer.byteLength(body, "utf8")),
    "X-Content-Type-Options": "nosniff", "X-Robots-Tag": "noindex, nofollow",
  } });
}
