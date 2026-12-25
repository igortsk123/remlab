// Обвязка ручек API партнёров v1: ключ из `Authorization: Bearer`, ответы без кэша, ошибки — закрытым списком (`contracts/partner-api.ts`).

import { NextResponse } from "next/server";
import { PARTNER_API_ERRORS, PARTNER_API_KEY_REVOKED_MESSAGE, type PartnerApiError } from "@/contracts/partner-api";
import { apiKeyHash, apiKeyRevoked, bearerKey, partnerByApiKey, type ApiPartner } from "@/lib/partner-api/keys";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { checkLimits, PRESETS, type Rule } from "@/lib/ratelimit";
import { isRuEntry, limitResponse, rulesFor } from "@/lib/ratelimit/http";

export const PARTNER_HEADERS = { "Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Content-Type-Options": "nosniff" } as const;

export const papiJson = (body: unknown, status = 200, extra: Record<string, string> = {}): Response =>
  NextResponse.json(body, { status, headers: { ...PARTNER_HEADERS, ...extra } });

export const papiFail = (status: number, error: PartnerApiError, extra: Record<string, string> = {}): Response =>
  papiJson({ error, message: PARTNER_API_ERRORS[error] }, status, extra);

/** Правила частоты запроса партнёра (П5, российский вход). Прямой адрес — как было: по адресу (`rulesFor`, «partnerApi»).
 *  Российский вход (`ruapi.*`, `RUAPI_HOSTS`): все приходят с адреса входа, а корзины посетителей (`ru:v:<код>`, общая `ru:none`) — для страниц,
 *  у программы партнёра кода посетителя нет. Поэтому там — по ключу (`partnerApiKey`, отпечаток sha256, сам ключ в счётчик не идёт)
 *  + общий потолок имени входа (`ru-agg:*` из `rulesFor`: выдуманные ключи лимит не отключают). Без ключа на входе — только общий потолок, дальше 401
 *  (ключ не того вида отсекается без запроса к базе — `bearerKey`). */
export function partnerRules(h: Headers, key: string | null, env = process.env): Rule[] {
  const base = rulesFor(h, "partnerApi", env).rules;
  if (!isRuEntry(h, env)) return base;
  const cap = base.filter((r) => r.key.startsWith("ru-agg:"));
  return key ? [...cap, ...PRESETS.partnerApiKey(apiKeyHash(key).slice(0, 32)).rules] : cap;
}

/** Партнёр запроса или готовый отказ: API выключен (`switch.ts`) → 404, как будто ручки нет (без записи в лимит частоты);
 *  лимит частоты (`partnerRules`) → 429/503, ключа нет/не тот/партнёр остановлен → 401 (без подсказки, что именно); отозванный ключ → 401 с фразой «ключ отозван»
 *  (код тот же `unauthorized`; Z130 r8: партнёр с отозванным ключом не должен искать ошибку в заголовке). */
export async function partnerOf(req: Request, opts: { readStopped?: boolean } = {}): Promise<{ partner: ApiPartner } | { res: Response }> {
  if (!partnerApiOn()) return { res: papiFail(404, "not_found") };
  const key = bearerKey(req.headers);
  const lim = await checkLimits({ paid: false, rules: partnerRules(req.headers, key) });
  if (!lim.ok) return { res: limitResponse(lim) };
  const partner = key ? await partnerByApiKey(key, opts.readStopped === true) : null;
  if (partner) return { partner };
  if (key && await apiKeyRevoked(key)) {                                          // отозван — своя фраза, код тот же (Z130 r8)
    return { res: papiJson({ error: "unauthorized", message: PARTNER_API_KEY_REVOKED_MESSAGE }, 401, { "WWW-Authenticate": "Bearer" }) };
  }
  return { res: papiFail(401, "unauthorized", { "WWW-Authenticate": "Bearer" }) };
}
