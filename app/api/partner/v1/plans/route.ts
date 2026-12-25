import { promises as fs } from "node:fs";
import { EXTERNAL_REF_RE, OFFICE_RE, PARTNER_API_ERRORS, partnerStatus, type PartnerApiError } from "@/contracts/partner-api";
import { publicOrigin } from "@/lib/http/origin";
import { papiFail, papiJson, partnerOf } from "@/lib/partner-api/http";
import type { ApiPartner } from "@/lib/partner-api/keys";
import { acceptPartnerUpload, partnerJob, type Accept } from "@/lib/partner-api/repo";
import { StripFailed, stripFile } from "@/lib/partner-api/strip";
import { takeUploadSlot, UPLOAD_RETRY_SEC } from "@/lib/partner-api/uploads";
import { randomJobId } from "@/lib/token";
import { trialDir } from "@/lib/trial/config";
import { receiveUpload } from "@/lib/trial/upload";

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
export async function POST(req: Request): Promise<Response> {
  const who = await partnerOf(req);
  if ("res" in who) return who.res;
  const release = takeUploadSlot(who.partner.partnerId, who.partner.concurrent);
  if (!release) return papiFail(429, "too_many_uploads", { "Retry-After": String(UPLOAD_RETRY_SEC) });
  try {
    return await accept(req, who.partner);
  } finally {
    release();
  }
}

async function accept(req: Request, partner: ApiPartner): Promise<Response> {
  const id = randomJobId();
  const dir = trialDir();
  const up = await receiveUpload(req, dir, id, { partner: true });
  if (!up.ok) {                                                     // закрытый список с фразой; чужой код /try (согласие и т. п.) — как обрыв
    return up.error in PARTNER_API_ERRORS ? papiFail(up.status, up.error as PartnerApiError) : papiFail(400, "upload_aborted");
  }
  const ref = up.externalRef ?? "";
  if (!EXTERNAL_REF_RE.test(ref)) {
    await fs.rm(up.partPath, { force: true }).catch(() => undefined);
    return papiFail(400, "bad_ref");
  }
  if (up.office && !OFFICE_RE.test(up.office)) {                      // код офиса необязателен; есть, но не того вида — отказ, файл не храним
    await fs.rm(up.partPath, { force: true }).catch(() => undefined);
    return papiFail(400, "bad_office");
  }
  try {
    up.bytes = await stripFile(up.partPath, up.mime);
  } catch (e) {
    await fs.rm(up.partPath, { force: true }).catch(() => undefined);
    await fs.rm(`${up.partPath}.strip`, { force: true }).catch(() => undefined);
    if (!(e instanceof StripFailed)) return papiFail(500, "internal");
    console.warn(`[partner-api] срез метаданных: ${e.message}`);                   // устройство файла, без содержимого
    return papiFail(415, "file_damaged");
  }
  let a: Accept;
  try {
    a = await acceptPartnerUpload(up, id, dir, partner, ref);
  } catch {
    return papiFail(500, "internal");
  }
  switch (a.kind) {
    case "new": return papiJson({ id: a.id, externalRef: ref, status: "queued", remaining: a.remaining }, 201);
    case "same": {
      const j = await partnerJob(partner.partnerId, a.id);
      return papiJson({ id: a.id, externalRef: ref, status: partnerStatus(j?.status ?? "queued"), remaining: null }, 200);
    }
    case "ref_conflict": return papiFail(422, "ref_conflict");
    // `buyerUrl` — страница для покупателя («сейчас не получится», /try/later, кадр 4в ЛК): партнёр может отправить покупателя на неё; без слов про пакет и лимит. Поле необязательное.
    case "limit_exhausted": return papiJson({ error: "limit_exhausted", message: PARTNER_API_ERRORS.limit_exhausted, buyerUrl: `${publicOrigin(req)}/try/later?p=${partner.partnerId}` }, 402);
    case "stopped": return papiFail(401, "unauthorized");
    case "busy": return papiFail(503, "busy", { "Retry-After": "120" });
    case "queue_full": return papiFail(429, "queue_full", { "Retry-After": "60" });
  }
}
