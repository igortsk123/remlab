import { guard } from "@/lib/ratelimit/http";
import { apiOpen } from "@/lib/trial/buyer-gate";
import { fail, trialJson } from "@/lib/trial/http";
import { bundleInfo } from "@/lib/trial/repo-bundle";
import { tourFotoStatus } from "@/lib/trial/foto-status";
import { tourPhotos, tourPhotosPending } from "@/lib/trial/repo-photo-done";
import { openTourId, openTrialId } from "@/lib/trial/open-id";
import { editorGateForKey } from "@/lib/trial/editor-gate";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Готовые фото тура (T-20261112-115 Ф1): страница тура (`index.html:loadShots`) после перезагрузки берёт снятое отсюда. Ворота — как у
// данных тура (`buyer-gate.ts:apiOpen`): до «Подтвердить планировку» — только ключ агента `?k=` (или воркер), после — всем по ссылке.
// Только `done`: адреса файлов внутри тура (`/try/<id>/tour/photos/…`, те же ворота), комната, вариант, номер состояния, позы, кто снял.
// `status` — «готово N из M» по комнатам, причина «фото нет» и предметы без модели (Z87-n3 шаг 4, `lib/trial/foto-status.ts`; нет ответа сервиса кадров — `null`).
// `pending` — сколько автофото ещё делается (Z30 Ф7, «Фото готовится…» в оболочке): сама очередь наружу не выходит, только число.
export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  const open = await openTrialId(id);
  // DEF-2812-005: страница тура открывается и у задания партнёра, которое /try не открывает (канал api, TRY_LOGIN выключен): она спрашивает /photos и получала 404.
  // Живой тур (`openTourId`) — те же ворота покупателя ниже; причины «фото нет» (`status`) покупателю партнёра не отдаём — только готовые кадры и число ожидающих.
  const tourOnly = !open && (await openTourId(id));
  const denied = open ? await editorGateForKey(req, id) : null;      // Z177: агент (с ключом) — только по сессии; покупатель (без ключа) — ворота ниже
  if (denied) return denied;
  const info = open || tourOnly ? await bundleInfo(id) : undefined;
  if (!info) return fail(404, "not_found");
  if (info === "expired") return fail(410, "expired");
  if (!(await apiOpen(req, id))) return fail(403, "not_active");
  const ready = info !== "not_ready";
  const [shots, pending, status] = ready ? await Promise.all([tourPhotos(id), tourPhotosPending(id), tourOnly ? null : tourFotoStatus(id)]) : [[], 0, null];
  return trialJson({ ok: true, shots, pending, status });
}
