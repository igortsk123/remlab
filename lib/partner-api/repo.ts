// Задание /try от партнёра (план partner-api-01 v4 § «Как идёт одна планировка», § «Ручки v1»): тот же `trial_jobs` и тот же воркер
// (P-071 «пакет = /try как есть»), плюс чей (`partner_id`), его номер (`partner_ref` = externalRef) и режим очереди, снятый с карточки.
// Приём — одной транзакцией: повтор того же номера → тот же заказ (даже при полной очереди и кончившемся лимите, v4 § 4), другой файл
// с тем же номером → конфликт; свой допуск партнёров (не общий с людьми /try); резерв генерации; переезд файла `.part` → `<id>.<ext>`.

import { promises as fs } from "node:fs";
import path from "node:path";
import { sql } from "drizzle-orm";
import { TOUR_LIVE_SQL } from "@/lib/trial/open-id";
import { db } from "@/lib/db";
import { bigDaySignal, daySpent, reserve } from "@/lib/partner-api/limit";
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

/** Сколько заданий ОДНОГО партнёра разом ждут воркера (дыра 6, Z130): больше — 429 `queue_full`, чтобы один партнёр или украденный ключ не занял общую очередь. */
export const partnerQueuePerPartner = (env = process.env): number => {
  const n = Number(env.PARTNER_QUEUE_PER_PARTNER);
  return Number.isInteger(n) && n > 0 ? n : 10;
};

/** Доля общей очереди, с которой принимаем только партнёров с пустой своей очередью (честная доля, дыра 6). */
export const FAIR_SHARE_FROM = 0.8;

/** Ключ блокировки допуска: счёт «ждут воркера» и вставка — по одному, иначе гонка пропустит больше предела (приёмка a1 З5).
 *  Порядок блокировок у всех приёмов один (номер заказа → очередь → строка партнёра) — взаимной блокировки нет. */
export const PARTNER_QUEUE_LOCK = "partner-queue";

export type Accept =
  | { kind: "new"; id: string; remaining: number; low: boolean }
  | { kind: "same"; id: string }
  | { kind: "queue_full" }
  | { kind: "ref_conflict" | "limit_exhausted" | "stopped" | "busy" };

type Q = <T>(s: ReturnType<typeof sql>) => Promise<T[]>;

/** `staged` — файл, принятый `receiveUpload`; `.part` на успехе переезжает, на любом отказе удаляется. */
export async function acceptPartnerUpload(
  staged: Staged, id: string, dir: string, partner: ApiPartner, externalRef: string, env = process.env, now = new Date(),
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
      const [c] = await q<{ n: number; mine: number }>(sql`select count(*)::int as n, (count(*) filter (where partner_id = ${partner.partnerId}))::int as mine
        from trial_jobs where partner_id is not null and status = 'queued'`);
      const all = c?.n ?? 0, mine = c?.mine ?? 0, max = partnerQueueMax(env);
      if (mine >= partnerQueuePerPartner(env)) return { kind: "queue_full" };                // свой потолок — раньше общего: чужим «занято» не видно
      if (all >= max || (all >= Math.ceil(max * FAIR_SHARE_FROM) && mine > 0)) return { kind: "busy" };   // общая очередь ≥ 80 % — только тем, у кого своей очереди нет
      const day = await daySpent(tx, partner.partnerId, now);                  // суточного потолка нет (владелец 26.12, TG 6329): считаем только для сигнала директору
      const r = await reserve(tx, partner.partnerId, id);
      if (!r.ok) return { kind: r.error };
      await bigDaySignal(tx, partner.partnerId, day.used + 1, day.dayStart);   // Z152-n2: только сигнал директору, приём не ограничивает
      // ключ правки — случайный и нигде не отдаётся: страница /try этого задания закрыта для всех (окна партнёра — ступень 2, К7/К8)
      await tx.execute(sql`insert into trial_jobs (id, input_hash, input_path, input_mime, input_bytes, listing_text, edit_key_hash, by_machine,
          partner_id, partner_ref, partner_speed, partner_office, partner_key_hash)
        values (${id}, ${staged.inputHash}, ${path.basename(finalPath)}, ${staged.mime}, ${staged.bytes}, ${staged.listing}, ${newEditKey().hash}, false,
          ${partner.partnerId}, ${externalRef}, ${partner.speed}, ${staged.office || null}, ${partner.keyHash})`);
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
  /** Тур открыт покупателю (`open-id.ts:TOUR_LIVE_SQL`): готово, не снято, срок не вышел — только тогда в ответе API есть `tourUrl`. */
  tour_live: boolean;
};

/** Результат задания для чертежа (П3) — только своего партнёра; чужое — null. */
export async function partnerJobResult(partnerId: string, id: string): Promise<{ id: string; partner_ref: string; status: string; result_version: number; result: unknown; expired: boolean } | null> {
  const [r] = await rows<{ id: string; partner_ref: string; status: string; result_version: number; result: unknown; expired: boolean }>(sql`select id, partner_ref, status,
      result_version, result, coalesce(result_expires_at < now(), false) as expired from trial_jobs where id = ${id} and partner_id = ${partnerId}`);
  return r ?? null;
}

/** Задание только своего партнёра: чужое — как «нет такого» (404, план § «Защита»: изоляция). */
export async function partnerJob(partnerId: string, id: string): Promise<PartnerJobRow | null> {
  const [r] = await rows<PartnerJobRow>(sql`select j.id, j.partner_ref, j.status, j.error_code, ${iso(sql`j.created_at`)} as created_at,
      ${iso(sql`j.finished_at`)} as finished_at, ${iso(sql`j.result_expires_at`)} as result_expires_at, ${TOUR_LIVE_SQL} as tour_live
    from trial_jobs j where j.id = ${id} and j.partner_id = ${partnerId}`);
  return r ?? null;
}
