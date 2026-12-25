// Чтение задания для страницы `/try/<id>` (план agent-trial-01, T-A). Наружу — только `trialJobView`: ни пути файла,
// ни текста объявления, ни аренды, ни воркера, ни деталей ошибки (поправки Codex 09.11).

import { sql } from "drizzle-orm";
import { trialErrorCode, trialJobViewS1, trialKomnatyDoc, type TrialJobView, type TrialJobViewS1 } from "@/contracts/trial";
import { readAreasState, readAsk } from "@/lib/trial/ask-store";
import { trialDir, trialReader } from "@/lib/trial/config";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { hasPlan } from "@/lib/trial/repo-plan";
import { scaleAsks, sizeAsk } from "@/lib/trial/size-ask";
import { AUTO_GO_REQUEST } from "@/lib/trial/komnaty-auto";
import { inLine, iso, jsonOf, rows, workerOnline } from "@/lib/trial/sql";
import { laneFilter, tryWorkersOnly } from "@/lib/partner-api/lane";

type ViewRow = {
  id: string; status: string; stage: string; stages: unknown; created_at: string; finished_at: string | null;
  elapsed_sec: number; error_code: string | null; result_version: number; bundle_version: number; queue_ahead: number | null;
  worker_alive: boolean; queue_busy: boolean; queue_free_at: string | null; rebuild: Last | string | null; scale_status: string | null;
  edit_key_hash: string | null; komnaty_state: string | null; komnaty: unknown; trace_seq: number | null;
  komnaty_shown_at: string | null; komnaty_go_at: string | null; komnaty_auto: boolean | null; vtoroj_itog: string | null;
};

/** Экран Э2 (С1): состояние видно всем (страница покупателя покажет «Строим план»), сама таблица (цитаты слов человека) — только с ключом правки. */
function komnatyView(r: ViewRow, k: string | null | undefined): TrialJobViewS1["komnaty"] {
  if (r.komnaty_state !== "wait" && r.komnaty_state !== "go") return null;
  const own = !!k && editKeyMatches(k, r.edit_key_hash);
  const doc = own && r.komnaty_state === "wait" && r.komnaty != null ? trialKomnatyDoc.safeParse(jsonOf(r.komnaty)) : null;
  return { state: r.komnaty_state, doc: doc?.success ? doc.data : null, shownAt: r.komnaty_shown_at, goAt: r.komnaty_go_at, auto: r.komnaty_state === "go" && r.komnaty_auto === true };
}
/** Итог второго прохода (T-20261205-27): `zamenen` → replaced, `ostavlen` → kept; прочее («не нужен», нет строки) — null. */
export function secondPassOf(itog: string | null | undefined): TrialJobView["secondPass"] {
  return itog === "zamenen" ? "replaced" : itog === "ostavlen" ? "kept" : null;
}
type Last = { status?: string; code?: string | null; kind?: string };
type RebuildPart = Pick<TrialJobView, "rebuild" | "rebuildError" | "listing" | "listingError" | "roomEdit" | "roomEditError" | "tourUpdate">;

const REBUILD_ERRORS = new Set(["stale", "lease_lost", "timeout", "pipeline_error", "internal"]);
const LISTING_ERRORS = new Set([...REBUILD_ERRORS, "source_gone", "no_match"]);
const NONE: RebuildPart = { rebuild: null, rebuildError: null, listing: null, listingError: null, roomEdit: null, roomEditError: null,
  tourUpdate: null };
const errOf = (r: Last, known: Set<string>) => (r.status === "failed" ? (known.has(r.code ?? "") ? r.code : "internal") : null);

/** Последняя пересборка задания → видимое состояние. «Обустроить»: `done` — уже не важно (новая версия пришла), ошибка — закрытым кодом.
 *  Текст агента (`kind: listing`, Р2-текст): ждёт, пока задание не `done`, — «принято, применим после сборки»; потом «применяем»; итог. */
function rebuildOf(raw: ViewRow["rebuild"], jobStatus: string): RebuildPart {
  const r = raw ? jsonOf<Last>(raw) : null;
  if (!r) return NONE;
  if (r.kind === "oblast") return NONE;       // «Поправить рамкой» (Z44): состояние правки показывает К4 (`trial_dorabotki`), а не общая пересборка
  if (r.kind === "listing") {
    const listing = r.status === "queued" && jobStatus !== "done" ? "accepted"
      : r.status === "queued" || r.status === "running" ? "applying" : r.status === "done" ? "done" : r.status === "failed" ? "failed" : null;
    return { ...NONE, listing, listingError: errOf(r, LISTING_ERRORS) as TrialJobView["listingError"] };
  }
  // «перечитать планировку» оператора (T-20261111-02): нейтрально «обновляем тур»; итог виден новой версией, неудача — тур прежний (без кода)
  if (r.kind === "reparse") return { ...NONE, tourUpdate: r.status === "queued" || r.status === "running" ? "applying" : null };
  if (r.kind === "edit") {                    // правка комнаты (T-20261110-36): страница держит «Пересобираю комнату…», пока не `done`
    const roomEdit = r.status === "queued" || r.status === "running" ? "applying" : r.status === "done" ? "done" : r.status === "failed" ? "failed" : null;
    return { ...NONE, roomEdit, roomEditError: errOf(r, REBUILD_ERRORS) as TrialJobView["roomEditError"] };
  }
  if (r.status !== "queued" && r.status !== "running" && r.status !== "failed") return NONE;
  return { ...NONE, rebuild: r.status, rebuildError: errOf(r, REBUILD_ERRORS) as TrialJobView["rebuildError"] };
}

/** undefined — нет такого задания; "expired" — результат снят по сроку (410). `k` — ключ правки из ссылки (таблица Э2 только с ним). */
export async function jobView(id: string, k?: string | null): Promise<TrialJobViewS1 | "expired" | undefined> {
  const [r] = await rows<ViewRow>(sql`select j.id, j.status, j.stage, j.stages, ${iso(sql`j.created_at`)} as created_at,
      ${iso(sql`j.finished_at`)} as finished_at,
      greatest(0, floor(extract(epoch from coalesce(j.finished_at, now()) - j.created_at)))::int as elapsed_sec,
      j.error_code, j.result_version, j.bundle_version, j.result->'scale'->>'status' as scale_status,
      case when j.status = 'queued' then (select count(*)::int from trial_jobs o
        where ${inLine(sql.raw("o"))}${laneFilter(sql.raw("o"), "try")} and (o.created_at, o.id) < (j.created_at, j.id)) end as queue_ahead,
      exists (select 1 from trial_workers w where ${workerOnline(sql.raw("w"))}${tryWorkersOnly(sql.raw("w"))}) as worker_alive,
      exists (select 1 from trial_workers w where ${workerOnline(sql.raw("w"))}${tryWorkersOnly(sql.raw("w"))} and w.paused_reason like 'etazhi_queue_busy%') as queue_busy,
      (select min(substring(w.paused_reason from 'свободно с ([0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z)')) from trial_workers w
        where ${workerOnline(sql.raw("w"))}${tryWorkersOnly(sql.raw("w"))} and w.paused_reason like 'etazhi_queue_busy%') as queue_free_at,
      (select jsonb_build_object('status', r.status, 'code', r.error_code, 'kind', r.kind) from trial_rebuilds r where r.job_id = j.id
        order by r.created_at desc, r.id desc limit 1) as rebuild,
      j.edit_key_hash, j.komnaty_state, case when j.komnaty_state = 'wait' then j.komnaty end as komnaty, j.trace_seq,
      ${iso(sql`j.komnaty_shown_at`)} as komnaty_shown_at, ${iso(sql`j.komnaty_go_at`)} as komnaty_go_at,
      (j.komnaty_pravki->>'request_id' = ${AUTO_GO_REQUEST}) as komnaty_auto,
      j.result->'etazhi'->'vtorojProhod'->>'itog' as vtoroj_itog
    from trial_jobs j where j.id = ${id}`);
  if (!r) return undefined;
  if (r.status === "expired") return "expired";
  const code = trialErrorCode.safeParse(r.error_code);
  const etazhi = trialReader() === "etazhi";   // T-try-etazhi-1: путь Этажей — окошки «размеры словами» и «площади» (пересборки) не показываем: воркер их не берёт
  return trialJobViewS1.parse({
    id: r.id, status: r.status, stage: r.stage, stages: jsonOf(r.stages), createdAt: r.created_at, finishedAt: r.finished_at,
    elapsedSec: r.elapsed_sec, queueAhead: r.queue_ahead, workerAlive: r.worker_alive,
    reader: etazhi ? "etazhi" : "legacy", queueBusy: etazhi && r.status === "queued" && r.queue_busy,
    queueFreeAt: etazhi && r.status === "queued" && r.queue_busy ? r.queue_free_at : null,
    errorCode: r.status === "failed" ? (code.success ? code.data : "internal") : null, planReady: r.status === "failed" && await hasPlan(r.id),
    resultVersion: r.result_version,
    bundleVersion: r.bundle_version, ...rebuildOf(r.rebuild, r.status), secondPass: secondPassOf(r.vtoroj_itog),
    // результат готов — его масштаб (данных страницы может и не быть); иначе — последняя опубликованная версия данных
    askSizes: etazhi ? false : scaleAsks(r.scale_status) || await sizeAsk(r.id, r.bundle_version),
    ask: etazhi ? null : await askView(r.id),
    komnaty: komnatyView(r, k), traceRunId: r.trace_seq,
  });
}

/** «Спросить площади» (план try-ploshchadi-01): вопрос читателя из папки задания + отметка «числа ушли / пропустил». Нет вопроса — null. */
async function askView(id: string): Promise<TrialJobView["ask"]> {
  const dir = trialDir();
  const a = await readAsk(dir, id);
  if (!a) return null;
  return { screen: a.doc.screen, rooms: a.doc.rooms, sheet: a.sheet, answered: await readAreasState(dir, id) };
}

/** Результат готового задания. "expired" — снят по сроку; "not_ready" — ещё нет (или задание не удалось). */
export async function jobResult(id: string): Promise<{ result: unknown; version: number } | "expired" | "not_ready" | undefined> {
  const [r] = await rows<{ status: string; result: unknown; result_version: number }>(
    sql`select status, result, result_version from trial_jobs where id = ${id}`);
  if (!r) return undefined;
  if (r.status === "expired") return "expired";
  if (r.status !== "done" || r.result == null) return "not_ready";
  return { result: jsonOf(r.result), version: r.result_version };
}
