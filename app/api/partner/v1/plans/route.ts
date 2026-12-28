import { PARTNER_API_ERRORS, partnerStatus, type PartnerApiError } from "@/contracts/partner-api";
import { publicOrigin } from "@/lib/http/origin";
import { papiFail, papiJson } from "@/lib/partner-api/http";
import { actorFromApiKey } from "@/lib/access/actor";
import { prinyatZadanie } from "@/lib/partner-api/prinyat";
import { partnerJob } from "@/lib/partner-api/repo";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Приём планировки от партнёра (план `.memory_bank/plans/partner-api-01.md` v4 § «Ручки v1» п. 1): multipart `file` (JPEG/PNG/WebP/PDF ≤ 15 МБ,
// тип по содержимому — `lib/trial/upload.ts`), `externalRef` (номер партнёра, без ПДн), необязательно `listing` (текст объявления).
// Режим очереди (`online`/`queue`) — из карточки партнёра, не из запроса (TG 4813). Повтор того же номера с тем же файлом — тот же заказ (200),
// даже при полной очереди и кончившемся лимите; другой файл с тем же номером — 422. Лимит кончился — 402 «лимит истёк» (+ `buyerUrl`), задания нет.
// Дальше — конвейер /try как есть; «не план» (решает Gemini на первом шаге) и наш сбой генерацию не списывают (TG 4851).
// Не больше N загрузок партнёра разом (N — его предел «одновременных запросов», по умолчанию 40, меняет админ; `lib/partner-api/uploads.ts`):
// лишняя — 429 `too_many_uploads`, файл не читаем.
// EXIF и метаданные PDF срезаем до записи в базу (`lib/partner-api/strip.ts`, § «Защита»: ПДн не берём); не разобрать устройство —
// 415 `file_damaged`, файл не храним. Повтор номера сверяется по исходному файлу (отпечаток — до среза).
// Z177: сам приём — общий для API, кабинета и /try за входом (`lib/partner-api/prinyat.ts`); тут только вид ответа.
export async function POST(req: Request): Promise<Response> {
  // Автор — из `lib/access` (зона А): сотрудник-агент у личного ключа, null у ключа компании; номер ключа — `left(key_hash, 16)`. Личный ключ агента без права API — 401.
  // Ключ остановленной компании не «неверный»: читает готовое, а приём отказывает 403 `company_stopped` (решение директора Р2).
  const who = await actorFromApiKey(req, { readStopped: true });
  if ("res" in who) return who.res;
  const { actor, partner } = who;
  const a = await prinyatZadanie(req, { partner, author: { staffId: actor.staffId, channel: "api", keyId: actor.keyId } });
  const seeBalance = actor.role === "company_key" || actor.role === "admin";             // агенту числовой остаток не показываем — «можно / пакет кончился» (Astra, ответ 3 § 1)
  switch (a.kind) {
    case "new": return papiJson({ id: a.id, externalRef: a.ref, status: "queued", remaining: seeBalance ? a.remaining : null, ...(seeBalance ? {} : { available: a.remaining > 0 }) }, 201);
    case "same": {
      const j = await partnerJob(partner.partnerId, a.id);
      return papiJson({ id: a.id, externalRef: a.ref, status: partnerStatus(j?.status ?? "queued"), remaining: null }, 200);
    }
    case "bad_file": return papiFail(a.status, a.error as PartnerApiError);
    case "internal": return papiFail(500, "internal");
    case "refuse":
      switch (a.why) {
        case "too_many_uploads": return papiFail(429, "too_many_uploads", { "Retry-After": String(a.retryAfter ?? 30) });
        case "ref_conflict": return papiFail(422, "ref_conflict");
        // `buyerUrl` — страница для покупателя («сейчас не получится», /try/later, кадр 4в ЛК): партнёр может отправить покупателя на неё; без слов про пакет и лимит. Поле необязательное.
        case "limit_exhausted": return papiJson({ error: "limit_exhausted", message: PARTNER_API_ERRORS.limit_exhausted, buyerUrl: `${publicOrigin(req)}/try/later?p=${partner.partnerId}` }, 402);
        case "stopped": return papiFail(403, "company_stopped");
        case "busy": return papiFail(503, "busy", { "Retry-After": "120" });
        case "queue_full": return papiFail(429, "queue_full", { "Retry-After": "60" });
        default: return papiFail(500, "internal");           // keys_not_configured — только lk/try
      }
  }
}
