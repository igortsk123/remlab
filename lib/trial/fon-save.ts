// Пересчёт мебели по «Сохранить» (Z30 Ф8, план советника fon-try-07 § 2; выключатель `pereschet_po_sohranit` в `tools/floorplan/etazhi/rules/fon-try.json`, по умолчанию ВЫКЛ).
// Сейчас черновик правки (`draft: true`) ничего не строит: всё считается после «Подтвердить планировку», и риелтор ждёт. С выключателем «Сохранить» ставит ФОНОВУЮ
// пересборку: тот же `edit`, что и «Подтвердить», но правки берутся вместе с черновиками (воркер получает их как обычные), а строка хода помечена `fon` — не `confirm`:
// ворота клиента (`buyer-gate.ts`) смотрят только на `progress.confirm`, черновики остаются черновиками (подтверждает их только «Подтвердить»), автофото после неё не ставятся.
// «Последний побеждает»: пересборка ждёт в очереди — следующие «Сохранить» едут с ней (воркер читает черновики при взятии, то есть самые свежие); идёт — после её публикации,
// если черновики с тех пор изменились, ставится ещё одна (`chainFon`), промежуточные состояния не строятся. «Подтвердить» над версией, где ровно эти правки уже собраны
// (`sameEditsAsVersion`), закрывается сразу (`repo-confirm.ts`); иначе — прежняя пересборка (ждущую фоновую она снимает).
// Подпись правок (`editsSig`) — хэш ЭФФЕКТИВНЫХ правок (подтверждённые + черновики поверх): воркеру при взятии записывается `progress.edits_sig`; версия «содержит» ту подпись, с которой
// собрана фоновой пересборкой, а версия любого другого пути — подпись подтверждённых правок. Совпало с текущей — пересобирать нечего; нет — версия устарела, пересборка нужна.

import { createHash } from "node:crypto";
import { sql, type SQL } from "drizzle-orm";
import FON_TRY from "@/tools/floorplan/etazhi/rules/fon-try.json";
import type { TrialOpeningEdit, TrialOpeningKind, TrialRoomEdit, TrialRoomSplit } from "@/contracts/trial";
import { randomToken } from "@/lib/token";
import { trialReader } from "@/lib/trial/config";
import { furnishedVersion } from "@/lib/trial/furnished";
import { q, type Tx } from "@/lib/trial/repo-rebuild";
import { jsonOf } from "@/lib/trial/sql";

/** Фоновый пересчёт по «Сохранить» включён: `pereschet_po_sohranit === true` в файле И путь Этажей. Остальное (нет файла, `"true"`, `1`) — выкл. */
export const fonSaveOn = (reader: string = trialReader(), file: Record<string, unknown> = FON_TRY): boolean =>
  file.pereschet_po_sohranit === true && reader === "etazhi";

type Ex = <T>(query: SQL) => Promise<T[]>;
type RoomRow = { panel: string; src_id: string; anchor: unknown; name: string; kind: string; w_cm: number | null; d_cm: number | null; built: boolean;
  dims_ok: boolean; contour: unknown; has_draft: boolean; split: unknown; removed: boolean };
type OpRow = { op_key: string; panel: string; src_idx: number | null; src_c: unknown; kind: TrialOpeningKind; c: unknown; width_cm: number; removed: boolean;
  built: boolean; has_draft: boolean };
export type Effective = { rooms: TrialRoomEdit[]; openings: TrialOpeningEdit[] };

/** Правки задания, как их видит сборка: `drafts` — подтверждённые И черновики поверх (значения `draft` заменяют основные); иначе — только подтверждённые, как у обычной пересборки.
 *  У строки с черновиком `built` = false: её комнату пересобрать надо. */
export async function loadEdits(ex: Ex, jobId: string, drafts: boolean): Promise<Effective> {
  const where = drafts ? sql`true` : sql`confirmed_at is not null`;
  const rooms = await ex<RoomRow>(sql`select panel, src_id, coalesce(draft->'anchor', anchor) as anchor, coalesce(draft->>'name', name) as name,
      coalesce(draft->>'kind', kind) as kind, case when draft is null then w_cm else (draft->>'w_cm')::int end as w_cm,
      case when draft is null then d_cm else (draft->>'d_cm')::int end as d_cm, built and draft is null as built, dims_ok,
      case when draft is null then contour else draft->'contour' end as contour, draft is not null as has_draft, split,
      case when draft is null then removed else coalesce((draft->>'removed')::boolean, false) end as removed
    from trial_room_edits where job_id = ${jobId} and ${where} order by created_at, room_key`);
  const ops = await ex<OpRow>(sql`select op_key, panel, src_idx, src_c, coalesce(draft->>'kind', kind) as kind, coalesce(draft->'c', c) as c,
      coalesce((draft->>'width_cm')::int, width_cm) as width_cm, coalesce((draft->>'removed')::boolean, removed) as removed,
      built and draft is null as built, draft is not null as has_draft
    from trial_opening_edits where job_id = ${jobId} and ${where} order by created_at, op_key`);
  return {
    rooms: rooms.map((e) => ({ panel: e.panel, srcId: e.src_id, anchor: jsonOf<{ x: number; y: number }>(e.anchor), name: e.name, kind: e.kind, wCm: e.w_cm,
      dCm: e.d_cm, built: e.built, dimsOk: e.dims_ok, contour: e.contour === null || e.contour === undefined ? null : jsonOf<[number, number][]>(e.contour),
      ...(e.split === null || e.split === undefined ? {} : { split: jsonOf<TrialRoomSplit>(e.split) }), ...(e.removed ? { removed: true } : {}) })),
    openings: ops.map((e) => ({
      panel: e.panel, key: e.op_key.slice(e.panel.length + 1), srcIdx: e.src_idx, srcC: e.src_c === null ? null : jsonOf<[number, number]>(e.src_c), kind: e.kind,
      c: jsonOf<[number, number]>(e.c), widthCm: e.width_cm, removed: e.removed, built: e.built })),
  };
}

/** Подпись набора правок: имя, вид, габариты, контур комнат и вид, положение, ширина, «снят» проёмов; порядок строк и флаги хода (`built`, `dimsOk`) не влияют. */
export function editsSig(e: Effective): string {
  const r = e.rooms.map((x) => [x.panel, x.srcId, x.name, x.kind, x.wCm, x.dCm, x.contour ?? null, x.split?.line ?? null, x.removed === true]).sort((a, b) => String(a[0] + "|" + a[1]).localeCompare(String(b[0] + "|" + b[1])));
  const o = e.openings.map((x) => [x.panel, x.key, x.kind, x.c, x.widthCm, x.removed]).sort((a, b) => String(a[0] + "|" + a[1]).localeCompare(String(b[0] + "|" + b[1])));
  return createHash("sha256").update(JSON.stringify([r, o])).digest("hex").slice(0, 32);
}

/** Есть неподтверждённые правки (черновики): новая строка без `confirmed_at` или `draft` у подтверждённой. */
export async function hasDrafts(tx: Tx, jobId: string): Promise<boolean> {
  const [r] = await q<{ n: number }>(tx, sql`select (select count(*) from trial_room_edits where job_id = ${jobId} and (confirmed_at is null or draft is not null))
      + (select count(*) from trial_opening_edits where job_id = ${jobId} and (confirmed_at is null or draft is not null)) as n`);
  return Number(r?.n ?? 0) > 0;
}

/** Подпись, которую «содержит» версия `version`: у фоновой пересборки — записанная при взятии (`edits_sig`), у версии любого другого пути — подпись подтверждённых правок. */
export async function versionSig(tx: Tx, jobId: string, version: number): Promise<string> {
  const [fon] = await q<{ sig: string | null }>(tx, sql`select progress->>'edits_sig' as sig from trial_rebuilds where job_id = ${jobId} and status = 'done'
      and result_version = ${version} and coalesce((progress->>'fon')::boolean, false) order by finished_at desc nulls last limit 1`);
  if (fon?.sig) return fon.sig;
  return editsSig(await loadEdits((s) => q(tx, s), jobId, false));
}

/** В версии `version` ровно те правки, что сейчас (с черновиками): «Подтвердить» не пересобирает. */
export async function sameEditsAsVersion(tx: Tx, jobId: string, version: number): Promise<boolean> {
  return editsSig(await loadEdits((s) => q(tx, s), jobId, true)) === (await versionSig(tx, jobId, version));
}

const insertFon = (tx: Tx, jobId: string, version: number) => tx.execute(sql`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind, progress)
    values (${randomToken()}, ${jobId}, ${"fon-" + randomToken(12)}, '[]'::jsonb, ${version}, 'edit', '{"fon": true}'::jsonb)`);

export type FonQueued = "off" | "not_furnished" | "queued" | "rides" | "later";
/** «Сохранить» (черновик принят, под замком задания): поставить фоновую пересборку. Уже есть ждущая — правки едут с ней (`rides`); идёт — после неё сработает `chainFon` (`later`).
 *  Версия без готовой мебели (идёт «стены» → мебель, Ф1) — не ставим: пересчитывать нечего. Сбой постановки не отменяет сохранение черновика (вызывающий ловит). */
export async function queueFonSave(tx: Tx, jobId: string, version: number, bundle: unknown, fon = fonSaveOn()): Promise<FonQueued> {
  if (!fon) return "off";
  if (!furnishedVersion(bundle)) return "not_furnished";
  const [active] = await q<{ status: string }>(tx, sql`select status from trial_rebuilds where job_id = ${jobId} and status in ('queued', 'running')`);
  if (active) return active.status === "queued" ? "rides" : "later";
  await insertFon(tx, jobId, version);
  return "queued";
}

/** «Сохранить» или «вернули к построенному» (черновик записан или снят, под замком задания): если версия не содержит текущие правки — фоновая пересборка. Своей точкой сохранения:
 *  сбой постановки не отменяет запись черновика (страница спросит «Подтвердить» — оно пересоберёт само). */
export async function fonAfterSave(tx: Tx, jobId: string, version: number, bundleText: string | null, fon = fonSaveOn()): Promise<FonQueued | "same" | "failed"> {
  if (!fon || bundleText === null) return "off";
  let bundle: unknown;
  try { bundle = JSON.parse(bundleText); } catch { return "off"; }
  try {
    return await tx.transaction(async (sp) => ((await sameEditsAsVersion(sp, jobId, version)) ? "same" : queueFonSave(sp, jobId, version, bundle, true)));
  } catch (e) {
    console.error(`[fon-save] ${jobId}: не поставлена фоновая пересборка: ${e instanceof Error ? e.message : String(e)}`);
    return "failed";
  }
}

/** Пересборка `edit` опубликована (внутри её транзакции, после записи версии): черновики с тех пор изменились (их подпись не та, что в версии) — ставим следующую фоновую. */
export async function chainFon(tx: Tx, jobId: string, version: number, json: string, builtSig: string | null, fon = fonSaveOn()): Promise<boolean> {
  if (!fon) return false;
  let bundle: unknown;
  try { bundle = JSON.parse(json); } catch { return false; }
  if (!furnishedVersion(bundle) || !(await hasDrafts(tx, jobId))) return false;
  const have = builtSig ?? editsSig(await loadEdits((s) => q(tx, s), jobId, false));
  if (editsSig(await loadEdits((s) => q(tx, s), jobId, true)) === have) return false;
  await insertFon(tx, jobId, version);
  return true;
}
