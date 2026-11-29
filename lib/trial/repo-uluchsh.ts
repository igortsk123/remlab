// /try С3 улучшатель: состояние шага у задания (`db/init/051-trial-uluchshatel.sql`) и комментарий владельца к улучшению.
// Комментарий — существующая отметка `learn` (041) с шагом `uluchshatel` в `rules` (план: новый вид отметки не заводить): её забирает воркер
// в журнал владельца (`owner_marks.py`, `pravila: ['uluchshatel']`), а агент разбора — как «комментарий для обучения» (`try_komment.learn_rows`).
// В отличие от `addMark` (Э4), задание не обязано быть готовым: окно улучшения открыто на Э2, до «Далее».

import { sql } from "drizzle-orm";
import type { TrialUluchshView, UluchshState, UluchshWhy } from "@/contracts/trial-uluchsh";
import { trialDir } from "@/lib/trial/config";
import { iso, rows } from "@/lib/trial/sql";
import { ZADANIE_MD5, ZADANIE_VERSIYA } from "@/lib/trial/uluchsh-zadanie";
import { writeUluchsh } from "@/lib/trial/uluchsh-store";

/** Код шага в `rules` отметки (≤ 12 знаков, как правила читателя). */
export const ULUCHSH_RULE = "uluchshatel";
/** Поле `reader` отметки: улучшатель, не читатель; `snapshot` — версия задания (A9c). */
export const ULUCHSH_READER = "uluchshatel";
export const ULUCHSH_SNAPSHOT = `${ZADANIE_VERSIYA}-${ZADANIE_MD5.slice(0, 8)}`;

export type UluchshSaved = { ok: true } | { ok: false; error: "not_found" | "expired" };

/** От воркера: задание есть и тур жив → картинка (если есть) подменой, состояние и причина — в строку. Повтор безвреден.
 *  Без картинки при wait/off имя снимается; при ok/fail без картинки — остаётся прежнее (повтор отправки без файла). */
export async function saveUluchsh(id: string, state: UluchshState, why: UluchshWhy | null, webp: Buffer | null, dir = trialDir()): Promise<UluchshSaved> {
  const [j] = await rows<{ status: string; alive: boolean }>(sql`select status,
      (result_expires_at is null or result_expires_at > now()) as alive from trial_jobs where id = ${id}`);
  if (!j) return { ok: false, error: "not_found" };
  if (j.status === "expired" || !j.alive) return { ok: false, error: "expired" };
  const name = webp ? await writeUluchsh(dir, id, webp) : null;
  const path = name ? sql`${name}` : state === "wait" || state === "off" ? sql`null` : sql`uluchsh_path`;
  // тур успел истечь между проверкой и записью — строку не трогаем; файл без строки снимет уборка сирот (`retention.ts:orphans`)
  await rows(sql`update trial_jobs set uluchsh_state = ${state}, uluchsh_why = ${why}, uluchsh_path = ${path}
    where id = ${id} and status <> 'expired'`);
  return { ok: true };
}

/** Строка для ручек владельца: состояние, имя картинки, лист (есть ли что показать слева), прошло секунд от загрузки, последний комментарий. */
export type UluchshRow = TrialUluchshView & { path: string | null };

export async function uluchshRow(id: string): Promise<UluchshRow | undefined> {
  const [r] = await rows<{ uluchsh_state: UluchshState | null; uluchsh_why: UluchshWhy | null; uluchsh_path: string | null; sec: number | string;
    source: boolean; comment: string | null }>(sql`select uluchsh_state, uluchsh_why, uluchsh_path,
      greatest(0, floor(extract(epoch from now() - created_at)))::int as sec,
      (preview_path is not null or (input_path is not null and input_deleted_at is null)) as source,
      (select m.comment from trial_owner_marks m where m.job_id = trial_jobs.id and m.mark = 'learn'
         and m.rules @> ${JSON.stringify([{ code: ULUCHSH_RULE }])}::jsonb order by m.created_at desc, m.id desc limit 1) as comment
    from trial_jobs where id = ${id} and status <> 'expired'`);
  if (!r) return undefined;
  return { state: r.uluchsh_state, why: r.uluchsh_why, sec: Number(r.sec), image: r.uluchsh_path != null, source: r.source, comment: r.comment,
    path: r.uluchsh_path };
}

export type UluchshComment = { ok: true; id: number; createdAt: string } | { ok: false; error: "not_found" | "no_step" };

/** Комментарий владельца к улучшению → отметка `learn` (читатель `uluchshatel`, версия задания, исход шага, причина — в `rules[0].text`). */
export async function addUluchshComment(id: string, comment: string): Promise<UluchshComment> {
  const [j] = await rows<{ uluchsh_state: string | null; uluchsh_why: string | null; input_hash: string | null }>(sql`select uluchsh_state, uluchsh_why,
      input_hash from trial_jobs where id = ${id} and status <> 'expired'`);
  if (!j) return { ok: false, error: "not_found" };
  if (!j.uluchsh_state) return { ok: false, error: "no_step" };
  const rules = [{ code: ULUCHSH_RULE, text: j.uluchsh_why ? `${j.uluchsh_state}:${j.uluchsh_why}` : j.uluchsh_state }];
  const [r] = await rows<{ id: string; created_at: string }>(sql`insert into trial_owner_marks
      (job_id, sheet_sha, reader, snapshot, snapshot_sha, verdict, rules, mark, comment)
    values (${id}, ${j.input_hash ?? ""}, ${ULUCHSH_READER}, ${ULUCHSH_SNAPSHOT}, ${ZADANIE_MD5}, ${j.uluchsh_state}, ${JSON.stringify(rules)}::jsonb,
      'learn', ${comment})
    returning id, ${iso(sql`created_at`)} as created_at`);
  return { ok: true, id: Number(r!.id), createdAt: r!.created_at };
}
