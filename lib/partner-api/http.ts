// Обвязка ручек API партнёров v1: ключ из `Authorization: Bearer`, ответы без кэша, ошибки — закрытым списком (`contracts/partner-api.ts`).

import { NextResponse } from "next/server";
import { PARTNER_API_ERRORS, type PartnerApiError } from "@/contracts/partner-api";
import { bearerKey, partnerByApiKey, type ApiPartner } from "@/lib/partner-api/keys";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { guard } from "@/lib/ratelimit/http";

export const PARTNER_HEADERS = { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff" } as const;

export const papiJson = (body: unknown, status = 200, extra: Record<string, string> = {}): Response =>
  NextResponse.json(body, { status, headers: { ...PARTNER_HEADERS, ...extra } });

export const papiFail = (status: number, error: PartnerApiError, extra: Record<string, string> = {}): Response =>
  papiJson({ error, message: PARTNER_API_ERRORS[error] }, status, extra);

/** Партнёр запроса или готовый отказ: API выключен (`switch.ts`) → 404, как будто ручки нет (без записи в лимит частоты);
 *  лимит частоты адреса → 429, ключа нет/не тот/отозван/партнёр остановлен → 401 (без подсказки, что именно). */
export async function partnerOf(req: Request): Promise<{ partner: ApiPartner } | { res: Response }> {
  if (!partnerApiOn()) return { res: papiFail(404, "not_found") };
  const limited = await guard(req, "partnerApi");
  if (limited) return { res: limited };
  const key = bearerKey(req.headers);
  const partner = key ? await partnerByApiKey(key) : null;
  return partner ? { partner } : { res: papiFail(401, "unauthorized", { "WWW-Authenticate": "Bearer" }) };
}
