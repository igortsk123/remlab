import { actorFromApiKey } from "@/lib/access/actor";
import { jobAccess } from "@/lib/access/jobs";
import { can } from "@/lib/access/roles";
import { papiFail, papiJson } from "@/lib/partner-api/http";
import { extendTour } from "@/lib/partner-api/limit";
import { validId } from "@/lib/trial/http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Продлить тур на 365 дней (договор п. 3.4; владелец 25.12, TG 5551): тур хранится 365 дней с готовности, ещё 365 — за ОДНУ планировку из пакета.
// Заголовок `Idempotency-Key` (до 64 знаков) и срок необязательны: повтор запроса с тем же ключом, а без ключа — того же тура за 2 минуты, не спишет вторую планировку.
// Тело необязательно: `{ "expiresAt": "<срок из GET /plans/{id}>" }` — продлить, только если срок всё ещё этот (повтор запроса второй раз не спишет).
// Чужая и несуществующая планировка — 404; не готова, снята или срок уже вышел — 409 `not_done`; нет планировок в пакете — 402 `limit_exhausted`, ничего не списано.
export async function POST(req: Request, ctx: { params: Promise<{ id: string }> }): Promise<Response> {
  const who = await actorFromApiKey(req);
  if ("res" in who) return who.res;
  // Z177-n46 (решение директора): продлевает тот, у кого есть право plans.extend (`lib/access/roles.ts`, как в кабинете) — ключ компании и администратор;
  // личный ключ агента — нет: 403 forbidden_perm до тела и до списания
  // (остановленная компания — прежний ответ company_stopped, а не «нет права»: у неё права урезаны до чтения)
  if (who.actor.readOnly) return papiFail(403, "company_stopped");
  if (!can(who.actor, "plans.extend")) return papiFail(403, "forbidden_perm");
  const { id } = await ctx.params;
  // необязательный `Idempotency-Key`: повтор с тем же ключом не спишет вторую планировку (Z130 №4); без него — окно повтора на тот же тур
  const rawKey = req.headers.get("idempotency-key");
  if (rawKey !== null && !/^[A-Za-z0-9_.:-]{1,64}$/.test(rawKey)) return papiFail(400, "bad_body");
  let expectedUntil: string | undefined;
  const text = await req.text();
  if (text.trim() !== "") {
    let body: unknown;
    try {
      body = JSON.parse(text);
    } catch {
      return papiFail(400, "bad_body");
    }
    // DEF-2812-002: тело, где нет срока, но есть что-то другое (`{"foo":1}`, массив, число, null), — не «продлить по умолчанию», а 400, и ничего не списано.
    // Продлить без срока можно только пустым телом или `{}`.
    if (body === null || typeof body !== "object" || Array.isArray(body)) return papiFail(400, "bad_body");
    const v = (body as { expiresAt?: unknown }).expiresAt;
    if (v === undefined && Object.keys(body).length > 0) return papiFail(400, "bad_body");
    if (v !== undefined) {
      if (typeof v !== "string" || !Number.isFinite(Date.parse(v))) return papiFail(400, "bad_body");
      expectedUntil = new Date(Date.parse(v)).toISOString();
    }
  }
  if (!validId(id)) return papiFail(404, "not_found");
  const acc = await jobAccess(who.actor, id, "view");   // чужая компания — 404; право продлевать проверено выше
  if (!acc.ok) return papiFail(acc.status, acc.error);
  const r = await extendTour(who.partner.partnerId, id, expectedUntil, rawKey ?? undefined);
  if (r.ok) return papiJson({ id, expiresAt: r.expiresAt, remaining: r.remaining, extendedDays: r.days });
  switch (r.error) {
    case "not_found": return papiFail(404, "not_found");
    case "not_done": return papiFail(409, "not_done");
    case "changed": return papiFail(409, "expires_changed");
    case "limit_exhausted": return papiFail(402, "limit_exhausted");
    default: return papiFail(403, "company_stopped");   // stopped: остановили между проверкой ключа и списанием (Р2)
  }
}
