// Задание /try от партнёра (план partner-api-01 v4 § «Как идёт одна планировка», § «Ручки v1»): тот же `trial_jobs` и тот же воркер
// (P-071 «пакет = /try как есть»), плюс чей (`partner_id`), его номер (`partner_ref` = externalRef) и режим очереди, снятый с карточки.
// Приём — одной транзакцией: повтор того же номера → тот же заказ (даже при полной очереди и кончившемся лимите, v4 § 4), другой файл
// с тем же номером → конфликт; свой допуск партнёров (не общий с людьми /try); резерв генерации; переезд файла `.part` → `<id>.<ext>`.

import { promises as fs } from "node:fs";
import path from "node:path";
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { reserve } from "@/lib/partner-api/limit";
import type { ApiPartner } from "@/lib/partner-api/keys";
import { iso, rows } from "@/lib/trial/sql";
import { inputName } from "@/lib/trial/storage";
import type { Staged } from "@/lib/trial/upload";
import { newEditKey } from "@/lib/trial/edit-key";

/** Сколько заданий партнёров разом ждут воркера (все партнёры вместе) — свой допуск, люди /try его не делят (`lib/trial/repo-create.ts`). */
export const partnerQueueMax = (env = process.env): number => {
  const n = Number(env.PARTNER_QUEUE_MAX);
  return Number.isInteger(n) && n > 0 ? n : 50;
};

/** Ключ блокировки допуска: счёт «ждут воркера» и вставка — по одному, иначе гонка пропустит больше предела (приёмка a1 З5).
 *  Порядок блокировок у всех приёмов один (номер заказа → очередь → строка партнёра) — взаимной блокировки нет. */
export const PARTNER_QUEUE_LOCK = "partner-queue";

export type Accept =
  | { kind: "new"; id: string; remaining: number; low: boolean }
  | { kind: "same"; id: string }
  | { kind: "ref_conflict" | "limit_exhausted" | "stopped" | "busy" };

type Q = <T>(s: ReturnType<typeof sql>) => Promise<T[]>;

/** `staged` — файл, принятый `receiveUpload`; `.part` на успехе переезжает, на любом отказе удаляется. */
export async function acceptPartnerUpload(
  staged: Staged, id: string, dir: string, partner: ApiPartner, externalRef: string, env = process.env,
): Promise<Accept> {
  const finalPath = path.join(dir, inputName(id, staged.mime));
  let renamed = false;
  try {
    const out = await db().transaction(async (tx): Promise<Accept> => {
      const q: Q = async (s) => (await tx.execute(s)) as never;
      await tx.execute(sql`select pg_advisory_xact_lock(hashtext(${`partner-ref|${partner.partnerId}|${externalRef}`}))`);
      const [was] = await q<{ id: string; input_hash: string | null }>(sql`select id, input_hash from trial_jobs
        where partner_id = ${partner.partnerId} and partner_ref = ${externalRef}`);
      if (was) return was.input_hash === staged.inputHash ? { kind: "same", id: was.id } : { kind: "ref_conflict" };
      await tx.execute(sql`select pg_advisory_xact_lock(hashtext(${PARTNER_QUEUE_LOCK}))`);
      const [c] = await q<{ n: number }>(sql`select count(*)::int as n from trial_jobs where partner_id is not null and status = 'queued'`);
      if ((c?.n ?? 0) >= partnerQueueMax(env)) return { kind: "busy" };
      const r = await reserve(tx, partner.partnerId, id);
      if (!r.ok) return { kind: r.error };
      // ключ правки — случайный и нигде не отдаётся: страница /try этого задания закрыта для всех (окна партнёра — ступень 2, К7/К8)
      await tx.execute(sql`insert into trial_jobs (id, input_hash, input_path, input_mime, input_bytes, listing_text, edit_key_hash, by_machine,
          partner_id, partner_ref, partner_speed)
        values (${id}, ${staged.inputHash}, ${path.basename(finalPath)}, ${staged.mime}, ${staged.bytes}, ${staged.listing}, ${newEditKey().hash}, false,
          ${partner.partnerId}, ${externalRef}, ${partner.speed})`);
      await fs.rename(staged.partPath, finalPath);
      renamed = true;
      return { kind: "new", id, remaining: r.remaining, low: r.low };
    });
    if (out.kind !== "new") await fs.rm(staged.partPath, { force: true });
    return out;
  } catch (e) {
    await fs.rm(staged.partPath, { force: true }).catch(() => undefined);
    if (renamed) await fs.rm(finalPath, { force: true }).catch(() => undefined);
    throw e;
  }
}

export type PartnerJobRow = {
  id: string; partner_ref: string; status: string; error_code: string | null;
  created_at: string; finished_at: string | null; result_expires_at: string | null;
};

/** Результат задания для чертежа (П3) — только своего партнёра; чужое — null. */
export async function partnerJobResult(partnerId: string, id: string): Promise<{ id: string; partner_ref: string; status: string; result_version: number; result: unknown } | null> {
  const [r] = await rows<{ id: string; partner_ref: string; status: string; result_version: number; result: unknown }>(sql`select id, partner_ref, status,
      result_version, result from trial_jobs where id = ${id} and partner_id = ${partnerId}`);
  return r ?? null;
}

/** Задание только своего партнёра: чужое — как «нет такого» (404, план § «Защита»: изоляция). */
export async function partnerJob(partnerId: string, id: string): Promise<PartnerJobRow | null> {
  const [r] = await rows<PartnerJobRow>(sql`select id, partner_ref, status, error_code, ${iso(sql`created_at`)} as created_at,
      ${iso(sql`finished_at`)} as finished_at, ${iso(sql`result_expires_at`)} as result_expires_at
    from trial_jobs where id = ${id} and partner_id = ${partnerId}`);
  return r ?? null;
}
