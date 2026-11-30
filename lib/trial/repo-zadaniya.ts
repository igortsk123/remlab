// /try: служебные кнопки владельца «Задание / Комментарий» у шагов с моделью (T-try-S3 ч.2, владелец TG 2376; `db/init/052-trial-zadaniya.sql`).
// Воркер присылает тексты заданий Gemini (`labels`, внутри документа Э2 `doc.zadaniya`), улучшателя (`uluchsh`, если звался) и Opus (`reader`, внутри
// результата `etazhi.zadaniya`). Комментарий к улучшателю — своя ручка `/uluchsh` (шаг `uluchshatel`), здесь только его задание.
// Сервер вынимает их при приёме и хранит в `trial_jobs.zadaniya` отдельно: публичные ответы (статус, результат по ключу правки) текстов не несут.
// Комментарий владельца к шагу — отметка `learn` (041) с шагом в `reader` и `rules[0].code` (как у улучшателя, `repo-uluchsh.ts`): её забирает воркер
// в журнал владельца (`owner_marks.py`, `pravila: ['labels'|'reader']`), а агент разбора — как «комментарий для обучения» (`try_komment.learn_rows`).

import { sql } from "drizzle-orm";
import type { TrialKomnatyDoc, TrialZadanie } from "@/contracts/trial";
import { trialZadanieShag, trialZadaniya } from "@/contracts/trial";
import { iso, jsonOf, rows } from "@/lib/trial/sql";

/** Документ Э2 без заданий + сами задания (битый список заданий не мешает таблице: отбрасывается, таблица идёт дальше). */
export function splitDoc(doc: TrialKomnatyDoc): { doc: TrialKomnatyDoc; zad: TrialZadanie[] } {
  const { zadaniya, ...rest } = doc;
  const z = trialZadaniya.safeParse(zadaniya ?? []);
  return { doc: rest, zad: z.success ? z.data : [] };
}

/** Результат (сырой JSON от воркера) без `etazhi.zadaniya` + сами задания. Остальное не трогается. */
export function splitResult(result: unknown): { result: unknown; zad: TrialZadanie[] } {
  const e = (result as { etazhi?: { zadaniya?: unknown } } | null)?.etazhi;
  if (!e || typeof e !== "object" || !("zadaniya" in e)) return { result, zad: [] };
  const z = trialZadaniya.safeParse(e.zadaniya);
  const etazhi = Object.fromEntries(Object.entries(e).filter(([key]) => key !== "zadaniya"));
  return { result: { ...(result as object), etazhi }, zad: z.success ? z.data : [] };
}

/** Положить задания задания-пробы: по ключу шага, новый текст того же шага заменяет прежний (повтор безвреден). Пустой список — ничего не делает. */
export async function saveZadaniya(id: string, list: TrialZadanie[]): Promise<void> {
  if (!list.length) return;
  const obj = Object.fromEntries(list.map((z) => [z.shag, z]));
  await rows(sql`update trial_jobs set zadaniya = coalesce(zadaniya, '{}'::jsonb) || ${JSON.stringify(obj)}::jsonb where id = ${id}`);
}

/** Задания для владельца (в порядке шагов); задания нет или истекло — пусто. */
export async function ownerZadaniya(id: string): Promise<TrialZadanie[]> {
  const [r] = await rows<{ zadaniya: unknown }>(sql`select zadaniya from trial_jobs where id = ${id} and status <> 'expired'`);
  const o = r?.zadaniya == null ? {} : jsonOf<Record<string, unknown>>(r.zadaniya);
  const z = trialZadaniya.safeParse(trialZadanieShag.options.map((k) => o[k]).filter(Boolean));
  return z.success ? z.data : [];
}

export type StepComment = { ok: true; id: number; createdAt: string } | { ok: false; error: "not_found" | "no_step" };

/** Комментарий владельца к шагу → отметка `learn`: `reader` = шаг, `snapshot` = версия задания, `snapshot_sha` = начало md5, `rules[0]` = `шаг: версия:md5`. */
export async function addStepComment(id: string, shag: TrialZadanie["shag"], comment: string): Promise<StepComment> {
  const [j] = await rows<{ input_hash: string | null; zadaniya: unknown }>(sql`select input_hash, zadaniya from trial_jobs where id = ${id} and status <> 'expired'`);
  if (!j) return { ok: false, error: "not_found" };
  const z = (j.zadaniya == null ? {} : jsonOf<Record<string, TrialZadanie | undefined>>(j.zadaniya))[shag];
  if (!z) return { ok: false, error: "no_step" };
  const rules = [{ code: shag, text: `${z.versiya}:${z.md5}` }];
  const [r] = await rows<{ id: string; created_at: string }>(sql`insert into trial_owner_marks
      (job_id, sheet_sha, reader, snapshot, snapshot_sha, verdict, rules, mark, comment)
    values (${id}, ${j.input_hash ?? ""}, ${shag}, ${z.versiya}, ${z.md5}, null, ${JSON.stringify(rules)}::jsonb, 'learn', ${comment})
    returning id, ${iso(sql`created_at`)} as created_at`);
  return { ok: true, id: Number(r!.id), createdAt: r!.created_at };
}
