import { guard } from "@/lib/ratelimit/http";
import { tourAccess } from "@/lib/trial/buyer-gate";
import { editKeyMatches, editKeyParam } from "@/lib/trial/edit-key";
import { fail } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { sourceRow } from "@/lib/trial/repo-source";
import { inputSheetResponse, ownerSheetResponse } from "@/lib/trial/tour-source";
import { openTrialId } from "@/lib/trial/open-id";
import { editorGate } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Лист человека на странице итога Э4 (план try-skvoznoy-02, С1): крупно слева и на весь экран с увеличением. По ссылке владельца — верный `?o=`
// (ADR-0418: исходник не видят покупатель и демо-гости): исходный файл-картинка, иначе превью (`tour-source.ts`).
// Э2 «номера комнат на плане» (T-nomera-komnat, коммит 4; ❓2 плана — да): загрузившему по ключу правки `?k=` ЭТОГО задания (проверка как у плана 3D:
// хэш в базе, постоянное время) — только исходная картинка (`inputSheetResponse`). Ни `?o=`, ни `?k=` — 404 как «нет такого»; чужой `?k=` — 403.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!(await openTrialId(id))) return fail(404, "not_found");
  const denied = await editorGate(req, id);                         // Z177: права сотрудника при каждом обращении (TRY_LOGIN=1; иначе ничего)
  if (denied) return denied;
  if (isOwnerRequest(req)) return ownerSheetResponse(await sourceRow(id));
  const k = editKeyParam(req);
  if (k === null) return fail(404, "not_found");
  const a = await tourAccess(id);
  if (!a) return fail(404, "not_found");
  if (!editKeyMatches(k, a.keyHash)) return fail(403, "forbidden");
  return inputSheetResponse(await sourceRow(id));
}
