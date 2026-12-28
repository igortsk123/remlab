// Загрузка планировки из кабинета партнёра (кнопка «Загрузить планировку» на «Заданиях», макет r7 № 1): тот же приём, что у API (`POST /api/partner/v1/plans`) —
// тот же файл (JPEG/PNG/WebP/PDF до 15 МБ, тип по содержимому), срез метаданных, не больше двух загрузок разом, списание из того же пакета, тот же конвейер /try.
// Свой номер задания партнёр не вводит: система ставит `lk-<номер задания>` (в «Заданиях» его можно заменить на свой — «Изменить номер»).

import { promises as fs } from "node:fs";
import { sql } from "drizzle-orm";
import { PARTNER_API_ERRORS } from "@/contracts/partner-api";
import type { ApiPartner } from "@/lib/partner-api/keys";
import { acceptPartnerUpload } from "@/lib/partner-api/repo";
import { StripFailed, stripFile } from "@/lib/partner-api/strip";
import { predelyOf, type PredelyRow } from "@/lib/partner-api/predely";
import { takeUploadSlot, UPLOAD_RETRY_SEC } from "@/lib/partner-api/uploads";
import { shortId } from "@/lib/lk/plans-view";
import { randomJobId } from "@/lib/token";
import { trialDir } from "@/lib/trial/config";
import { rows } from "@/lib/trial/sql";
import { receiveUpload } from "@/lib/trial/upload";

export type CabinetUpload = { status: number; body: Record<string, unknown>; retryAfter?: number };

const fail = (status: number, error: string, retryAfter?: number): CabinetUpload => ({ status, body: { error }, retryAfter });

export async function cabinetUpload(req: Request, partnerId: string): Promise<CabinetUpload> {
  const [p] = await rows<{ mode: "test" | "live"; speed: "online" | "queue" } & PredelyRow>(sql`select mode, speed, api_concurrent, api_keys_max, api_rate10 from partners where id = ${partnerId} and not stopped`);
  if (!p) return fail(401, "unauthorized");
  const lim = predelyOf(p);
  const partner: ApiPartner = { partnerId, mode: p.mode, speed: p.speed, keyKind: p.mode, concurrent: lim.concurrent, rate10: lim.rate10, keyHash: null };   // из кабинета ключа нет: в отчёте это «ключ не указан»
  const release = takeUploadSlot(partnerId, lim.concurrent);
  if (!release) return fail(429, "too_many_uploads", UPLOAD_RETRY_SEC);
  try {
    const id = randomJobId();
    const dir = trialDir();
    const up = await receiveUpload(req, dir, id, { partner: true });
    if (!up.ok) return up.error in PARTNER_API_ERRORS ? fail(up.status, up.error) : fail(400, "upload_aborted");
    try {
      up.bytes = await stripFile(up.partPath, up.mime);
    } catch (e) {
      await fs.rm(up.partPath, { force: true }).catch(() => undefined);
      await fs.rm(`${up.partPath}.strip`, { force: true }).catch(() => undefined);
      return e instanceof StripFailed ? fail(415, "file_damaged") : fail(500, "internal");
    }
    const a = await acceptPartnerUpload(up, id, dir, partner, `lk-${id}`);
    switch (a.kind) {
      case "new": return { status: 201, body: { id: a.id, short: shortId(a.id), status: "queued", remaining: a.remaining } };
      case "same": return { status: 200, body: { id: a.id, short: shortId(a.id), status: "queued", remaining: null } };
      case "limit_exhausted": return fail(402, "limit_exhausted");
      case "stopped": return fail(401, "unauthorized");
      case "busy": return fail(503, "busy", 120);
      default: return fail(500, "internal");
    }
  } catch {
    return fail(500, "internal");
  } finally {
    release();
  }
}
