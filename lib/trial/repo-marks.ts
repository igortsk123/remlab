// Отметки владельца к заданию пробы (T-try-etazhi-1; `db/init/040-trial-etazhi-marks.sql`): «можно строить» / «нужна правка» + комментарий;
// `learn` — «Комментарий для обучения» со страницы итога Э4 (С1, `041-trial-owner-marks-learn.sql`).
// Поля читателя (лист, снимок, исход сторожа и правила) пишет СЕРВЕР из результата задания (`result.etazhi`) — тело запроса их не несёт.
// Воркер DEV забирает несинхронизированные строки и пишет их в журнал владельца (`tools/floorplan/owner_marks.py`), потом подтверждает.

import { sql } from "drizzle-orm";
import { etazhiBlock, trialMarkRow, type TrialMarkKind, type TrialMarkRow } from "@/contracts/trial";
import { iso, jsonOf, rows } from "@/lib/trial/sql";

type Row = {
  id: string; job_id: string; mark: string; comment: string; created_at: string; sheet_sha: string; reader: string;
  snapshot: string | null; snapshot_sha: string | null; verdict: string | null; rules: unknown; trace_run_id: number | null;
};
/** Номер записи прогона (запись шагов Э2) — `trial_jobs.trace_seq` (= `generation_runs.seq`, `/trace N`; пишет `repo-trace.ts`); нет — null, строка без номера. */
const TRACE = sql`(select j.trace_seq from trial_jobs j where j.id = trial_owner_marks.job_id)`;
/** Тот же номер для страницы итога Э4 (GET отметки, `summary.traceRunId`). */
export async function traceSeq(jobId: string): Promise<number | null> {
  const [r] = await rows<{ trace_seq: number | null }>(sql`select trace_seq from trial_jobs where id = ${jobId}`);
  return r?.trace_seq ?? null;
}
const COLS = sql`id, job_id, mark, comment, ${iso(sql`created_at`)} as created_at, sheet_sha, reader, snapshot, snapshot_sha, verdict, rules, ${TRACE} as trace_run_id`;

const view = (r: Row): TrialMarkRow => trialMarkRow.parse({
  id: Number(r.id), jobId: r.job_id, mark: r.mark, comment: r.comment, createdAt: r.created_at, sheetSha: r.sheet_sha, reader: r.reader,
  snapshot: r.snapshot, snapshotSha: r.snapshot_sha, verdict: r.verdict, rules: jsonOf(r.rules) ?? [], traceRunId: r.trace_run_id == null ? null : Number(r.trace_run_id),
});

export type AddMark = { ok: true; mark: TrialMarkRow } | { ok: false; error: "not_found" | "not_done" | "not_etazhi" };

/** Новая отметка. Только у готового задания, прочитанного путём Этажей (в результате есть `etazhi`); читатель/снимок/исход — из результата. */
export async function addMark(jobId: string, mark: TrialMarkKind, comment: string): Promise<AddMark> {
  const [j] = await rows<{ status: string; etazhi: unknown }>(sql`select status, result->'etazhi' as etazhi from trial_jobs where id = ${jobId}`);
  if (!j) return { ok: false, error: "not_found" };
  if (j.status !== "done") return { ok: false, error: "not_done" };
  const e = etazhiBlock.safeParse(j.etazhi == null ? null : jsonOf(j.etazhi));
  if (!e.success) return { ok: false, error: "not_etazhi" };
  const b = e.data;
  const [r] = await rows<Row>(sql`insert into trial_owner_marks (job_id, sheet_sha, reader, snapshot, snapshot_sha, verdict, rules, mark, comment)
    values (${jobId}, ${b.sheetSha}, ${b.reader}, ${b.snapshot.name}, ${b.snapshot.sha256}, ${b.verdict}, ${JSON.stringify(b.rules)}::jsonb, ${mark}, ${comment})
    returning ${COLS}`);
  return { ok: true, mark: view(r!) };
}

/** Последняя отметка задания (главная); нет — null. */
export async function lastMark(jobId: string): Promise<TrialMarkRow | null> {
  const [r] = await rows<Row>(sql`select ${COLS} from trial_owner_marks where job_id = ${jobId} order by created_at desc, id desc limit 1`);
  return r ? view(r) : null;
}

/** Несинхронизированные отметки по порядку (воркеру в журнал). */
export async function unsyncedMarks(limit = 20): Promise<TrialMarkRow[]> {
  const r = await rows<Row>(sql`select ${COLS} from trial_owner_marks where synced_at is null order by id limit ${limit}`);
  return r.map(view);
}

/** Воркер записал в журнал — отметить. Повтор безвреден. → сколько строк отмечено. */
export async function ackMarks(ids: number[]): Promise<number> {
  const list = sql.join(ids.map((i) => sql`${i}::bigint`), sql`, `);
  const r = await rows<{ id: string }>(sql`update trial_owner_marks set synced_at = now() where id in (${list}) and synced_at is null returning id`);
  return r.length;
}
