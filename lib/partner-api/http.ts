// Обвязка ручек API партнёров v1: ключ из `Authorization: Bearer`, ответы без кэша, ошибки — закрытым списком (`contracts/partner-api.ts`).

import { NextResponse } from "next/server";
import { PARTNER_API_ERRORS, PARTNER_API_KEY_REVOKED_MESSAGE, type PartnerApiError } from "@/contracts/partner-api";
import { apiKeyHash, apiKeyKnown, apiKeyRevoked, bearerKey, partnerByApiKey, type ApiPartner } from "@/lib/partner-api/keys";
import PREDELY from "@/lib/partner-api/predely.json";
import { partnerRoutesOn } from "@/lib/partner-api/switch";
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
 *  рабочий ключ — порог «за 10 минут» на партнёра (по умолчанию 600, `predely.json`; свой — админ, `partners.api_rate10`; Z130 №5); ключа нет/не тот/партнёр остановлен —
 *  считаем запрос в лимит частоты адреса (`partnerRules`, 600 за 10 минут: защита от перебора ключей) → 429/503, иначе 401 (без подсказки, что именно); отозванный ключ → 401 с фразой «ключ отозван»
 *  (код тот же `unauthorized`; Z130 r8: партнёр с отозванным ключом не должен искать ошибку в заголовке). */
export async function partnerOf(req: Request, opts: { readStopped?: boolean } = {}): Promise<{ partner: ApiPartner } | { res: Response }> {
  if (!partnerRoutesOn()) return { res: papiFail(404, "not_found") };
  const key = bearerKey(req.headers);
  const unknown = key ? keyMiss.has(key) : false;                                // этого выдуманного ключа в базе нет — только что проверяли, второй раз не ходим (Z130 №5)
  const partner = key && !unknown ? await partnerByApiKey(key, opts.readStopped === true) : null;
  if (partner) {                                                                  // рабочий ключ: порог «за 10 минут» на партнёра (по умолчанию 600, `predely.json`; свой — админ)
    if (partner.rate10 !== null) {
      const own = await checkLimits({ paid: false, rules: [{ key: `partner-api:rate10:${partner.partnerId}`, limit: partner.rate10, windowSec: 600 }] });
      if (!own.ok) return { res: limitResponse(own) };
    }
    return { partner };
  }
  const lim = await checkLimits({ paid: false, rules: partnerRules(req.headers, key) });   // неверный/чужой ключ или без ключа: 600 за 10 минут с адреса (защита от перебора), Z139
  if (!lim.ok) return { res: limitResponse(lim) };
  const revoked = key && !unknown ? await apiKeyRevoked(key) : false;
  const known = key && !unknown && !revoked ? await apiKeyKnown(key) : false;
  if (key && !unknown && !revoked && !known) keyMiss.put(key);   // в таблице ключей нет вообще: запомнить (остановленный партнёр и отозванный ключ — настоящие, их не запоминаем)
  // Р2 (28.12): ключ настоящий, компания остановлена, ручка — изменение (без readStopped) — 403 company_stopped, не 401. Выдуманный ключ сюда не доходит (known — false).
  if (key && known && !opts.readStopped && (await partnerByApiKey(key, true))) return { res: papiFail(403, "company_stopped") };
  if (revoked) {                                                                  // отозван — своя фраза, код тот же (Z130 r8)
    return { res: papiJson({ error: "unauthorized", message: PARTNER_API_KEY_REVOKED_MESSAGE }, 401, { "WWW-Authenticate": "Bearer" }) };
  }
  return { res: papiFail(401, "unauthorized", { "WWW-Authenticate": "Bearer" }) };
}

/** Память о выдуманных ключах (Z130 №5): ключа с таким отпечатком в таблице ключей нет — повтор не ходит в базу `missKeySec` секунд (перебор не грузит базу).
 *  Только «в базе нет вообще»: отозванный ключ и ключ остановленного партнёра не запоминаются, поэтому «Возобновить» и новая фраза «ключ отозван» действуют сразу.
 *  Хранится отпечаток sha256, не сам ключ; записей не больше `max` (при переполнении сбрасывается целиком — память не раздуть перебором). */
export class KeyMiss {
  private readonly m = new Map<string, number>();
  constructor(private readonly ttlMs = PREDELY.missKeySec * 1000, private readonly max = 2000, private readonly now: () => number = Date.now) {}
  has(key: string): boolean {
    const k = apiKeyHash(key);
    const until = this.m.get(k);
    if (until === undefined) return false;
    if (until <= this.now()) { this.m.delete(k); return false; }
    return true;
  }
  put(key: string): void {
    if (this.ttlMs <= 0) return;
    if (this.m.size >= this.max) this.m.clear();
    this.m.set(apiKeyHash(key), this.now() + this.ttlMs);
  }
  clear(): void { this.m.clear(); }
}
export const keyMiss = new KeyMiss();
