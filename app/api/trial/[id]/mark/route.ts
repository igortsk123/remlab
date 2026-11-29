import { floorplanResult, trialMarkIn } from "@/contracts/trial";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { fail, parseBody, trialJson, validId } from "@/lib/trial/http";
import { isOwnerRequest } from "@/lib/trial/owner-key";
import { addMark, lastMark } from "@/lib/trial/repo-marks";
import { hasPlan } from "@/lib/trial/repo-plan";
import { jobResult } from "@/lib/trial/repo-public";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Отметка владельца «можно строить / нужна правка» + комментарий (T-try-etazhi-1). ТОЛЬКО по ссылке владельца: верный `?o=` (`lib/trial/owner-key.ts`);
// без него — 404 как «нет такого» (ручка себя не выдаёт). Поля читателя/снимка/исхода сервер берёт из результата задания, не из тела.
// GET — последняя отметка (страница показывает «сохранено») и итог читателя (`summary`: etazhi, scale, rooms, hasPlan — есть ли план Этажей для «Посмотреть в 3D»).
// Каждый POST — новая строка, последняя по времени главная; `learn` («Комментарий для обучения», Э4) — только с непустым комментарием.
/** Номер записи прогона (запись шагов Э2) из результата: `traceRunId` верхнего уровня или в `etazhi`; нет — null (строка итога без номера). */
function traceRunOf(result: unknown): string | null {
  const o = result && typeof result === "object" ? (result as Record<string, unknown>) : null;
  const e = o?.etazhi && typeof o.etazhi === "object" ? (o.etazhi as Record<string, unknown>) : null;
  const v = o?.traceRunId ?? e?.traceRunId;
  return (typeof v === "string" || typeof v === "number") && String(v).length <= 64 ? String(v) : null;
}

export async function GET(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  // итог для страницы проверки: блок читателя и масштаб из результата (сам результат целиком — только по ключу правки `?k=`, ворота покупателя)
  const r = await jobResult(id);
  const parsed = r && r !== "expired" && r !== "not_ready" ? floorplanResult.safeParse(r.result) : null;
  const summary = parsed?.success
    ? { etazhi: parsed.data.etazhi ?? null, scale: parsed.data.scale, rooms: parsed.data.panels.reduce((n, p) => n + p.rooms.length, 0),
        hasPlan: await hasPlan(id), traceRunId: traceRunOf(r && typeof r === "object" ? r.result : null) }
    : null;
  return trialJson({ ok: true, mark: await lastMark(id), summary });
}

export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const limited = await guard(req, "trialRead");
  if (limited) return limited;
  const { id } = await ctx.params;
  if (!validId(id) || !isOwnerRequest(req)) return fail(404, "not_found");
  const body = await parseBody(req, trialMarkIn, 16 * 1024);
  if (body instanceof Response) return body;
  const r = await addMark(id, body.mark, body.comment.trim());
  if (!r.ok) return fail(r.error === "not_found" ? 404 : 409, r.error);
  return trialJson({ ok: true, mark: r.mark }, 201);
}
