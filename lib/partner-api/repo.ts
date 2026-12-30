// Задание /try от партнёра (план partner-api-01 v4 § «Как идёт одна планировка», § «Ручки v1»): тот же `trial_jobs` и тот же воркер
// (P-071 «пакет = /try как есть»), плюс чей (`partner_id`), его номер (`partner_ref` = externalRef) и режим очереди, снятый с карточки.
// Приём — одной транзакцией: повтор того же номера → тот же заказ (даже при полной очереди и кончившемся лимите, v4 § 4), другой файл
// с тем же номером → конфликт; свой допуск партнёров (не общий с людьми /try); резерв генерации; переезд файла `.part` → `<id>.<ext>`.

import { promises as fs } from "node:fs";
import path from "node:path";
import { sql } from "drizzle-orm";
import { TOUR_LIVE_SQL } from "@/lib/trial/open-id";
import { db } from "@/lib/db";
import { bigDaySignal, daySpent, hasLedgerStaff, reserve, resetLedgerStaff } from "@/lib/partner-api/limit";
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

/** Окно «двойного клика» (Z177 В4): тот же файл от того же автора в кабинете или /try за входом в эти секунды — то же задание, а не второе. */
export const DOUBLE_CLICK_SEC = 30;

/** Чьё задание и откуда (Z177): канал, автор, ключ API; `edit` — настоящий ключ правки (для `lk`/`try`: хэш и шифр), без него — случайный и нигде не отдаётся (`api`).
 *  `dedupe` — защита двойного клика: у `lk`/`try` без `clientRef` номер случаен, и повтор отправки сам по себе не узнать. */
export type AcceptExtra = {
  channel: "api" | "lk" | "try"; staffId: number | null; keyId: string | null;
  edit?: { hash: string; enc: string | null }; dedupe?: boolean;
};

// Колонки автора и канала (миграция зоны А `095-partner-agent.sql`) могут быть ещё не применены: проверяем один раз за жизнь процесса.
let authorColumns: Promise<boolean> | null = null;
export function hasAuthorColumns(): Promise<boolean> {
  authorColumns ??= rows<{ n: number }>(sql`select count(*)::int as n from information_schema.columns
    where table_name = 'trial_jobs' and column_name in ('source_channel', 'created_by_staff_id', 'api_key_id')`)
    .then(async (r) => (r[0]?.n ?? 0) === 3 && await hasLedgerStaff(), () => false);   // и автор в журнале лимита (096)
  return authorColumns;
}
/** Только для тестов: забыть кэш наличия колонок. */
export const resetAuthorColumns = (): void => { authorColumns = null; resetLedgerStaff(); };

/** `staged` — файл, принятый `receiveUpload`; `.part` на успехе переезжает, на любом отказе удаляется. */
export async function acceptPartnerUpload(
  staged: Staged, id: string, dir: string, partner: ApiPartner, externalRef: string, env = process.env, now = new Date(), extra?: AcceptExtra,
): Promise<Accept> {
  const withAuthor = extra ? await hasAuthorColumns() : false;
  const finalPath = path.join(dir, inputName(id, staged.mime));
  let renamed = false;
  try {
    const out = await db().transaction(async (tx): Promise<Accept> => {
      const q: Q = async (s) => (await tx.execute(s)) as never;
      // Astra (ответ 3 § 1): повтор ищем по (компания, номер, СОТРУДНИК) — как уникальный индекс миграции 095 `(partner_id, coalesce(created_by_staff_id, 0), partner_ref)`:
      // у двух агентов один и тот же `externalRef` — два разных задания, повтор у каждого свой; у ключа компании сотрудник пуст. Без колонок автора — как раньше.
      const who = extra && withAuthor ? extra.staffId : undefined;
      await tx.execute(sql`select pg_advisory_xact_lock(hashtext(${`partner-ref|${partner.partnerId}|${who ?? 0}|${externalRef}`}))`);
      const byStaff = who === undefined ? sql`` : sql` and created_by_staff_id is not distinct from ${who}`;
      const [was] = await q<{ id: string; input_hash: string | null }>(sql`select id, input_hash from trial_jobs
        where partner_id = ${partner.partnerId} and partner_ref = ${externalRef}${byStaff}`);
      if (was) return was.input_hash === staged.inputHash ? { kind: "same", id: was.id } : { kind: "ref_conflict" };
      if (extra?.dedupe) {                                                     // двойной клик без clientRef: тот же файл, тот же автор, за последние секунды (замок — на файл партнёра)
        await tx.execute(sql`select pg_advisory_xact_lock(hashtext(${`partner-dup|${partner.partnerId}|${staged.inputHash}`}))`);
        const author = sql` and created_by_staff_id is not distinct from ${extra.staffId}`;   // автор обязателен (приём без колонок до сюда не доходит)
        const [dup] = await q<{ id: string }>(sql`select id from trial_jobs where partner_id = ${partner.partnerId} and input_hash = ${staged.inputHash}
          and partner_ref ~ '^(lk|try)-' and created_at > now() - make_interval(secs => ${DOUBLE_CLICK_SEC})${author} order by created_at desc limit 1`);
        if (dup) return { kind: "same", id: dup.id };
      }
      await tx.execute(sql`select pg_advisory_xact_lock(hashtext(${PARTNER_QUEUE_LOCK}))`);
      const [c] = await q<{ n: number; mine: number }>(sql`select count(*)::int as n, (count(*) filter (where partner_id = ${partner.partnerId}))::int as mine
        from trial_jobs where partner_id is not null and status = 'queued'`);
      const all = c?.n ?? 0, mine = c?.mine ?? 0, max = partnerQueueMax(env);
      if (mine >= partnerQueuePerPartner(env)) return { kind: "queue_full" };                // свой потолок — раньше общего: чужим «занято» не видно
      if (all >= max || (all >= Math.ceil(max * FAIR_SHARE_FROM) && mine > 0)) return { kind: "busy" };   // общая очередь ≥ 80 % — только тем, у кого своей очереди нет
      const day = await daySpent(tx, partner.partnerId, now);                  // суточного потолка нет (владелец 26.12, TG 6329): считаем только для сигнала директору
      const r = await reserve(tx, partner.partnerId, id, extra && withAuthor ? extra.staffId : undefined);
      if (!r.ok) return { kind: r.error };
      await bigDaySignal(tx, partner.partnerId, day.used + 1, day.dayStart);   // Z152-n2: только сигнал директору, приём не ограничивает
      // api: ключ правки — случайный и нигде не отдаётся (страница /try задания закрыта, К7/К8). lk/try (Z177): настоящий хэш и шифр — вошедший открывает редактор (зона Г)
      const edit = extra?.edit ?? { hash: newEditKey().hash, enc: null };
      await tx.execute(sql`insert into trial_jobs (id, input_hash, input_path, input_mime, input_bytes, listing_text, edit_key_hash, edit_key_enc, by_machine,
          partner_id, partner_ref, partner_speed, partner_office, partner_key_hash)
        values (${id}, ${staged.inputHash}, ${path.basename(finalPath)}, ${staged.mime}, ${staged.bytes}, ${staged.listing}, ${edit.hash}, ${edit.enc}, false,
          ${partner.partnerId}, ${externalRef}, ${partner.speed}, ${staged.office || null}, ${partner.keyHash})`);
      if (extra && withAuthor) {
        await tx.execute(sql`update trial_jobs set source_channel = ${extra.channel}, created_by_staff_id = ${extra.staffId}, api_key_id = ${extra.keyId} where id = ${id}`);
      }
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
  created_at: string; started_at: string | null; finished_at: string | null; result_expires_at: string | null;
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
      ${iso(sql`j.started_at`)} as started_at, ${iso(sql`j.finished_at`)} as finished_at, ${iso(sql`j.result_expires_at`)} as result_expires_at, ${TOUR_LIVE_SQL} as tour_live
    from trial_jobs j where j.id = ${id} and j.partner_id = ${partnerId}`);
  return r ?? null;
}
