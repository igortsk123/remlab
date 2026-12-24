// Проба связи партнёра (П5, план partner-api-01; совет v4 § 7: из России соединение открывается, но после 14–24 КБ данные иногда перестают идти —
// короткая проверка покажет «всё хорошо» при сломанной дороге). Ручки `GET|POST /api/partner/v1/proba` (1 и 15 МБ туда и обратно со сверкой
// отпечатка) и `POST /api/partner/v1/ping` (пробное сообщение на адрес партнёра — тот же путь, подпись и повторы, что у прочих сообщений).
// Генерации не тратит; байты пробы нигде не храним.

import { createCipheriv, createHash, randomBytes } from "node:crypto";
import { sql } from "drizzle-orm";
import { EVENT_ID } from "@/lib/partner-api/settle";
import { rows } from "@/lib/trial/sql";

export const MB = 1024 * 1024;
export const PROBA_SIZES_MB: readonly number[] = [1, 15];
/** Тело `POST /proba` — не больше файла планировки (15 МБ). */
export const PROBA_MAX_BYTES = 15 * MB;

/** Кусок тела `GET /proba`: в памяти на пробу — около двух кусков, а не 15 МБ и копия (приёмка a1 У2). */
export const PROBA_CHUNK = 64 * 1024;
/** Место пробы держится не дольше этого (клиент пропал, а поток не закрылся): потом освобождается само. */
export const PROBA_SLOT_MAX_MS = 15 * 60_000;

/** Случайные байты пробы потоком: поток ключа AES-256-CTR со случайным ключом (не сжимается, как случайные байты), прогнанный дважды —
 *  сперва ради отпечатка (он уходит заголовком до тела), потом телом кусками по 64 КБ. `onEnd` — один раз: тело ушло целиком или оборвалось. */
export function probaStream(bytes: number, onEnd: () => void = () => undefined): { sha256: string; body: ReadableStream<Uint8Array> } {
  const key = randomBytes(32);
  const iv = randomBytes(16);
  const zero = Buffer.alloc(PROBA_CHUNK);
  const h = createHash("sha256");
  const first = createCipheriv("aes-256-ctr", key, iv);
  for (let left = bytes; left > 0; left -= PROBA_CHUNK) h.update(first.update(zero.subarray(0, Math.min(PROBA_CHUNK, left))));
  const again = createCipheriv("aes-256-ctr", key, iv);
  let left = bytes;
  let ended = false;
  const end = () => {
    if (ended) return;
    ended = true;
    onEnd();
  };
  const body = new ReadableStream<Uint8Array>({
    pull(ctl) {
      if (left <= 0) {
        ctl.close();
        end();
        return;
      }
      const n = Math.min(PROBA_CHUNK, left);
      left -= n;
      ctl.enqueue(new Uint8Array(again.update(zero.subarray(0, n))));
    },
    cancel() {
      end();
    },
  }, { highWaterMark: 1 });
  return { sha256: h.digest("hex"), body };
}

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
