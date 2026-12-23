// Проба связи партнёра (П5, план partner-api-01; совет v4 § 7: из России соединение открывается, но после 14–24 КБ данные иногда перестают идти —
// короткая проверка покажет «всё хорошо» при сломанной дороге). Ручки `GET|POST /api/partner/v1/proba` (1 и 15 МБ туда и обратно со сверкой
// отпечатка) и `POST /api/partner/v1/ping` (пробное сообщение на адрес партнёра — тот же путь, подпись и повторы, что у прочих сообщений).
// Генерации не тратит; байты пробы нигде не храним.

import { createHash } from "node:crypto";
import { sql } from "drizzle-orm";
import { EVENT_ID } from "@/lib/partner-api/settle";
import { rows } from "@/lib/trial/sql";

export const MB = 1024 * 1024;
export const PROBA_SIZES_MB: readonly number[] = [1, 15];
/** Тело `POST /proba` — не больше файла планировки (15 МБ). */
export const PROBA_MAX_BYTES = 15 * MB;

export type ProbaRead = { ok: true; bytes: number; sha256: string } | { ok: false; error: "too_large" | "bad_size" | "upload_aborted" };

/** Тело пробы потоком: отпечаток sha256 и число байт; больше предела — сразу отказ (дальше не читаем), пусто — `bad_size`. */
export async function readProba(req: Request, cap = PROBA_MAX_BYTES): Promise<ProbaRead> {
  const len = Number(req.headers.get("content-length"));
  if (Number.isFinite(len) && len > cap) return { ok: false, error: "too_large" };
  const reader = req.body?.getReader();
  if (!reader) return { ok: false, error: "bad_size" };
  const h = createHash("sha256");
  let n = 0;
  try {
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      n += value.length;
      if (n > cap) {
        await reader.cancel().catch(() => undefined);
        return { ok: false, error: "too_large" };
      }
      h.update(value);
    }
  } catch {
    return { ok: false, error: "upload_aborted" };
  }
  return n > 0 ? { ok: true, bytes: n, sha256: h.digest("hex") } : { ok: false, error: "bad_size" };
}

/** Пробное сообщение `ping` в очередь отправки (`lib/partner-api/webhook.ts` шлёт раз в минуту). Адреса у партнёра нет — `no_webhook`. */
export async function queuePing(partnerId: string): Promise<{ eventId: string } | "no_webhook"> {
  const [r] = await rows<{ event_id: string }>(sql`insert into partner_webhook_outbox (event_id, partner_id, type, payload)
    select ${EVENT_ID}, p.id, 'ping', jsonb_build_object('ping', true) from partners p
    where p.id = ${partnerId} and p.webhook_url is not null and p.webhook_secret_enc is not null
    returning event_id`);
  return r ? { eventId: r.event_id } : "no_webhook";
}
