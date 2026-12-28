// Один приём задания для всех трёх входов (Z177, зона В; контракт `~/remlab-logs/T-20261228-z177/kontrakt-v.md` § 2):
// API партнёра (`POST /api/partner/v1/plans`), кабинет («Загрузить планировку») и /try за входом (`POST /api/trial` при `TRY_LOGIN=1`).
// Одинаково для всех: слот загрузок → файл → срез метаданных → `acceptPartnerUpload` (резерв генерации, свой допуск, дубли) → отпустить слот.
// Права проверяет вызывающий маршрут ДО этого (тело файла без права не читаем, резерва нет); тут прав нет. Формулы резерва и расчёта — как были (`limit.ts`, `settle.ts`).

import { promises as fs } from "node:fs";
import { sql } from "drizzle-orm";
import { usageEvent } from "@/lib/usage/emit";
import { EXTERNAL_REF_RE, OFFICE_RE, PARTNER_API_ERRORS } from "@/contracts/partner-api";
import type { ApiPartner } from "@/lib/partner-api/keys";
import { acceptPartnerUpload, hasAuthorColumns, type AcceptExtra } from "@/lib/partner-api/repo";
import { StripFailed, stripFile } from "@/lib/partner-api/strip";
import { takeUploadSlot, UPLOAD_RETRY_SEC } from "@/lib/partner-api/uploads";
import { randomJobId } from "@/lib/token";
import { trialDir } from "@/lib/trial/config";
import { newEditKey } from "@/lib/trial/edit-key";
import { sealEditKey } from "@/lib/trial/key-box";
import { rows } from "@/lib/trial/sql";
import { receiveUpload } from "@/lib/trial/upload";

export type Channel = "api" | "lk" | "try";

/** Кто принимает: компания (пределы и режим — как `ApiPartner` у API) и автор (сотрудник; у ключа компании `staffId = null`; `keyId` — только у API). */
export type Intake = {
  partner: ApiPartner;
  author: { staffId: number | null; channel: Channel; keyId: string | null };
};

export type Prinyato =
  | { kind: "new"; id: string; remaining: number; low: boolean; ref: string; editKey?: string }
  | { kind: "same"; id: string; ref: string }
  | { kind: "refuse"; why: "limit_exhausted" | "stopped" | "busy" | "queue_full" | "ref_conflict" | "too_many_uploads" | "keys_not_configured" | "not_migrated"; retryAfter?: number }
  | { kind: "bad_file"; status: number; error: string }
  | { kind: "internal" };

/** Номер одной отправки формы (кабинет, /try): случайный на нажатие, 8–40 знаков; в паре с сотрудником (номер задания — `<канал>-<сотрудник>-<clientRef>`). Кривой — как нет (тогда работает страховка по файлу и автору). */
export const CLIENT_REF_RE = /^[A-Za-z0-9_-]{8,40}$/;

const RETRY = { too_many_uploads: UPLOAD_RETRY_SEC, busy: 120, queue_full: 60 } as const;

async function dropPart(path: string): Promise<void> {
  await fs.rm(path, { force: true }).catch(() => undefined);
  await fs.rm(`${path}.strip`, { force: true }).catch(() => undefined);
}

async function prinyat(req: Request, who: Intake, o: { env?: NodeJS.ProcessEnv; now?: Date } = {}): Promise<Prinyato> {
  const { partner, author } = who;
  const env = o.env ?? process.env;
  // Решение директора Р2: остановленная компания ничего не меняет — отказ до файла, слота и резерва (в базе не пишем); и у ключа API, и у кабинета, и у /try
  const [st] = await rows<{ stopped: boolean }>(sql`select stopped from partners where id = ${partner.partnerId}`);
  if (!st || st.stopped) return { kind: "refuse", why: "stopped" };
  const withKey = author.channel !== "api";                       // lk и try — редактируемые: настоящий ключ правки (зона Г); api — закрытый
  if (withKey && sealEditKey("probe", "probe", env) === null) return { kind: "refuse", why: "keys_not_configured" };
  // Решение директора 28.12 (расхождение 4): новый режим (lk, try) без записи автора и канала не работает — отказ ДО файла и резерва, деньги не трогаем.
  if (withKey && !(await hasAuthorColumns())) return { kind: "refuse", why: "not_migrated" };
  const release = takeUploadSlot(partner.partnerId, partner.concurrent);
  if (!release) return { kind: "refuse", why: "too_many_uploads", retryAfter: RETRY.too_many_uploads };
  try {
    const id = randomJobId();
    const dir = trialDir();
    const up = await receiveUpload(req, dir, id, { partner: true });
    if (!up.ok) return { kind: "bad_file", status: up.status, error: up.error in PARTNER_API_ERRORS ? up.error : "upload_aborted" };
    let ref: string;
    let dedupe = false;
    if (author.channel === "api") {
      ref = up.externalRef ?? "";
      if (!EXTERNAL_REF_RE.test(ref)) {
        await dropPart(up.partPath);
        return { kind: "bad_file", status: 400, error: "bad_ref" };
      }
      if (up.office && !OFFICE_RE.test(up.office)) {               // код офиса (a3) необязателен; есть, но не того вида — отказ, файл не храним
        await dropPart(up.partPath);
        return { kind: "bad_file", status: 400, error: "bad_office" };
      }
    } else if (up.clientRef && CLIENT_REF_RE.test(up.clientRef)) {
      ref = `${author.channel}-${author.staffId ?? 0}-${up.clientRef}`;     // уникален в паре (компания, сотрудник): чужой clientRef даёт СВОЁ новое задание, чужое не возвращается (расхождение 5)
    } else {
      ref = `${author.channel}-${id}`;
      dedupe = true;                                              // нет номера отправки — страховка «тот же файл, тот же автор, 30 с»
    }
    try {
      up.bytes = await stripFile(up.partPath, up.mime);
    } catch (e) {
      await dropPart(up.partPath);
      if (!(e instanceof StripFailed)) return { kind: "internal" };
      console.warn(`[prinyat] срез метаданных: ${e.message}`);       // устройство файла, без содержимого
      return { kind: "bad_file", status: 415, error: "file_damaged" };
    }
    const key = withKey ? newEditKey() : null;
    const extra: AcceptExtra = {
      channel: author.channel, staffId: author.staffId, keyId: author.keyId, dedupe,
      ...(key ? { edit: { hash: key.hash, enc: sealEditKey(id, key.key, env) } } : {}),
    };
    const a = await acceptPartnerUpload(up, id, dir, partner, ref, env, o.now, extra).catch(() => null);
    if (!a) return { kind: "internal" };
    switch (a.kind) {
      case "new": return { kind: "new", id: a.id, remaining: a.remaining, low: a.low, ref, ...(key ? { editKey: key.key } : {}) };
      case "same": return { kind: "same", id: a.id, ref };
      case "queue_full": return { kind: "refuse", why: "queue_full", retryAfter: RETRY.queue_full };
      case "busy": return { kind: "refuse", why: "busy", retryAfter: RETRY.busy };
      default: return { kind: "refuse", why: a.kind };
    }
  } catch {
    return { kind: "internal" };
  } finally {
    release();
  }
}

/** Приём задания (API, кабинет, /try за входом). Отказ до создания задания (нет остатка, остановлена, занято, дубль с другим файлом, плохой файл) — событие `intake.rejected`
 *  зоны З (`lib/usage`: компания, сотрудник, канал, причина `why`); пишется после ответа приёма, статистика приём не ломает (`usageEvent` не бросает). */
export async function prinyatZadanie(req: Request, who: Intake, o: { env?: NodeJS.ProcessEnv; now?: Date } = {}): Promise<Prinyato> {
  const r = await prinyat(req, who, o);
  const why = r.kind === "refuse" ? r.why : r.kind === "bad_file" ? r.error : null;
  if (why && /^[a-z0-9_]{1,40}$/.test(why)) {
    await usageEvent("intake.rejected", { partnerId: who.partner.partnerId, staffId: who.author.staffId, channel: who.author.channel, why, ...(o.now ? { at: o.now } : {}) });
  }
  return r;
}
