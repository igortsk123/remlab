// Правка комнаты в туре пробы (план trial-room-edit-01, Е3; `db/init/028-trial-room-edits.sql`; T-20261110-36). Под блокировкой строки
// задания (`for update`), как «Обустроить» (`repo-rebuild.ts`): ключ → повтор `request_id` → задание готово → версия данных та, что видит
// страница (иначе `stale`) → комната есть в этой версии → порог 10 см по каждой оси от ПОСЛЕДНЕЙ построенной геометрии (меньше — ось как
// была; ничего не изменилось — `unchanged`, без работы) → правка в таблицу (одна на комнату, новая заменяет) → пересборка `edit`: ждущая
// правка уже стоит — новая едет с ней (без второй работы и без счёта), другая активная — `busy` → суточный лимит правок → вставка.
// Черновик (`draft: true`, T-20261111-16; `repo-draft.ts`): тот же разбор, но без пересборки, суточного счёта и `busy` (можно и во время
// идущей пересборки — публикация её не пометит: `built` ставится только подтверждённым); вернули к построенному — черновик снимается.

import { sql } from "drizzle-orm";
import type { TrialRoomEditIn } from "@/contracts/trial";
import { db } from "@/lib/db";
import { randomToken } from "@/lib/token";
import { readBundle } from "@/lib/trial/bundle";
import { trialDir } from "@/lib/trial/config";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { fonAfterSave } from "@/lib/trial/fon-save";
import { splitContour } from "@/lib/trial/plan-edit";
import { checkContour, sameContour, scaleContour, type Pt } from "@/lib/trial/room-contour";
import { checkDraftLimit, DraftLimit, dropRoomDraft, seenRequest, writeRoomDraft } from "@/lib/trial/repo-draft";
import { q, type Tx } from "@/lib/trial/repo-rebuild";
import { roomKindOf } from "@/lib/trial/room-kind";
import { TRIAL_ROOM_EDIT_LIMITS } from "@/lib/trial/upload-limits";

export const EDIT_THRESHOLD_CM = 10;

export type RoomEditAsk =
  | { ok: true; repeated: boolean; unchanged: boolean; edit: { id: string; status: string } | null; draft?: true; areaM2?: number }
  | { ok: false; status: number; error: string; version?: number };

type Box = { x: number; y: number; w: number; d: number };
type PlanRoom = { id: string; src_id: unknown; contour?: unknown; name?: string | null; kind: string; bbox: Box; edited?: { w: number; d: number } | null; flags?: unknown };
export type RoomNow = {
  panel: string; srcId: string; name: string; title: string; kind: string; orig: Box; w: number; d: number; anchor: { x: number; y: number };
  /** лоджия или балкон (флаг `outdoor` плана): жилой не считается */
  outdoor: boolean;
  /** контур комнаты, как его видит страница (после построенных правок); null — в плане его нет */
  contour: Pt[] | null;
};
type Bundle = { trial?: { panels?: { id: string; rooms?: PlanRoom[] }[] }; apartment_rooms?: { id?: string; titleRu?: string }[] };
type JobRow = { status: string; edit_key_hash: string | null; bundle_version: number; past_term: boolean };
const no = (status: number, error: string, version?: number): RoomEditAsk => ({ ok: false, status, error, ...(version !== undefined ? { version } : {}) });
const r1 = (v: number) => Math.round(v);

/** Комната страницы в версии данных → панель, id прочитанного плана, текущие имя и габариты (правка или как прочитано) и центр в долях
 *  охвата панели (по нему правка находит комнату, если перечитывание плана сменило id). */
export function roomNow(bundle: unknown, room: string): RoomNow | null {
  const b = bundle as Bundle;
  const panels = b?.trial?.panels ?? [];
  const title = String(b?.apartment_rooms?.find((x) => x.id === room)?.titleRu ?? "");
  for (const p of panels) {
    const rooms = p.rooms ?? [];
    const r = rooms.find((x) => x.id === room);
    if (!r || !r.bbox || r.src_id === undefined || r.src_id === null) continue;
    const bs = rooms.filter((x) => x.bbox).map((x) => x.bbox);
    const x0 = Math.min(...bs.map((b) => b.x)), y0 = Math.min(...bs.map((b) => b.y));
    const sx = Math.max(...bs.map((b) => b.x + b.w)) - x0 || 1, sy = Math.max(...bs.map((b) => b.y + b.d)) - y0 || 1;
    const c = { x: (r.bbox.x + r.bbox.w / 2 - x0) / sx, y: (r.bbox.y + r.bbox.d / 2 - y0) / sy };
    return { panel: p.id, srcId: String(r.src_id), name: String(r.name ?? ""), title, kind: r.kind, orig: r.bbox,
      outdoor: Array.isArray(r.flags) && r.flags.includes("outdoor"),
      w: r.edited?.w ?? r.bbox.w, d: r.edited?.d ?? r.bbox.d, anchor: { x: +c.x.toFixed(4), y: +c.y.toFixed(4) },
      contour: Array.isArray(r.contour) && r.contour.every((p) => Array.isArray(p) && p.length === 2 && Number.isFinite(p[0]) && Number.isFinite(p[1]))
        ? (r.contour as Pt[]) : null };
  }
  return null;
}

/** Порог 10 см по каждой оси: меньше — ось остаётся как построена. → итоговые габариты; null — как прочитано (правки размера нет). */
export function nextDims(now: RoomNow, w: number, d: number): { w: number; d: number } | null {
  const nw = Math.abs(w - now.w) < EDIT_THRESHOLD_CM ? now.w : w, nd = Math.abs(d - now.d) < EDIT_THRESHOLD_CM ? now.d : d;
  return Math.abs(nw - now.orig.w) < 1 && Math.abs(nd - now.orig.d) < 1 ? null : { w: r1(nw), d: r1(nd) };
}

/** Итоговые габариты (`nextDims`) = построенные, до целого см. Прочитанный охват дробный (350.7), а правка хранит целые: без округления
 *  обеих сторон «вернули как было» не узнавалось и черновик не снимался (T-20261111-19/2, тур «Этажи»). */
export function sameAsBuilt(now: RoomNow, dims: { w: number; d: number } | null): boolean {
  return r1(dims?.w ?? now.orig.w) === r1(now.w) && r1(dims?.d ?? now.orig.d) === r1(now.d);
}

export async function askRoomEdit(id: string, inp: TrialRoomEditIn, dir = trialDir()): Promise<RoomEditAsk> {
  return db().transaction(async (tx): Promise<RoomEditAsk> => {
    const [job] = await q<JobRow>(tx, sql`select status, edit_key_hash, bundle_version,
        coalesce(result_expires_at < now(), false) as past_term from trial_jobs where id = ${id} for update`);
    if (!job) return no(404, "not_found");
    if (job.status === "expired" || job.past_term) return no(410, "expired");
    if (!editKeyMatches(inp.k, job.edit_key_hash)) return no(403, "forbidden");
    if (await seenRequest(tx, "room", id, inp.request_id)) {
      if (inp.draft) return { ok: true, repeated: true, unchanged: false, edit: null, draft: true };
      const [last] = await q<{ id: string; status: string }>(tx, sql`select id, status from trial_rebuilds where job_id = ${id} and kind = 'edit'
          order by created_at desc, id desc limit 1`);
      return { ok: true, repeated: true, unchanged: false, edit: last ?? null };
    }
    if (job.status !== "done") return no(409, "not_ready");
    if (job.bundle_version !== inp.base_version) return no(409, "stale", job.bundle_version);
    const text = await readBundle(dir, id, job.bundle_version);
    let now: RoomNow | null = null;
    let parsed: unknown = null;
    try { parsed = text === null ? null : JSON.parse(text); now = parsed === null ? null : roomNow(parsed, inp.room); } catch { now = null; }
    if (!now) return no(422, "bad_room");
    if (inp.remove) return removeDraft(tx, id, inp, now, parsed, job.bundle_version, text);
    if (inp.split) return splitDraft(tx, id, inp, now, parsed, job.bundle_version, text);
    // контур (S4): охват и площадь считает сервер по контуру, `w_cm`/`d_cm` клиента не берём; «как построено» — тот же контур страницы
    // Контур уже хранится у комнаты (тянули стену), а пришли только габариты/имя (окно правки): правка — полное состояние комнаты, поэтому
    // контур не теряем: габариты масштабируют ХРАНИМЫЙ контур (от центра охвата, как `room_edits._scaled`), без габаритов — он остаётся
    const roomKey0 = `${now.panel}|${now.srcId}`;
    let cIn: readonly Pt[] | undefined = inp.contour;
    if (!cIn) {
      const [prev] = await q<{ c: unknown }>(tx, sql`select coalesce(draft->'contour', contour) as c from trial_room_edits
          where job_id = ${id} and room_key = ${roomKey0}`);
      const stored = Array.isArray(prev?.c) ? (prev!.c as Pt[]) : null;
      const want = nextDims(now, inp.w_cm, inp.d_cm);
      if (stored) cIn = want ? scaleContour(stored, want.w, want.d) : stored;
    }
    const chk = cIn ? checkContour(cIn) : null;
    if (chk && !chk.ok) return no(422, chk.error);
    const contour = cIn && chk?.ok ? (cIn.map((p) => [p[0], p[1]]) as [number, number][]) : null;
    const dims = chk?.ok ? { w: r1(chk.bbox.w), d: r1(chk.bbox.d) } : nextDims(now, inp.w_cm, inp.d_cm);
    const sameDims = contour ? sameContour(contour, now.contour) : sameAsBuilt(now, dims);
    const areaM2 = chk?.ok ? chk.areaM2 : undefined;
    // окошко показывает подпись страницы (`titleRu`), сборщик хранит подпись плана (`name`) — любое из них = имя не меняли
    const sameName = inp.name === now.name || inp.name === now.title;
    const roomKey = roomKey0;
    if (sameName && sameDims) {
      if (inp.draft) {
        await dropRoomDraft(tx, id, roomKey);                    // вернули к построенному — черновика больше нет
        await fonAfterSave(tx, id, job.bundle_version, text);    // версия могла быть собрана с этим черновиком — пересобрать без него (Ф8)
      }
      return { ok: true, repeated: false, unchanged: true, edit: null };
    }
    const kind = sameName ? now.kind : roomKindOf(inp.name);
    const name = (sameName ? now.name || now.title : inp.name).slice(0, 60) || inp.name;
    if (inp.draft) {                                             // черновик: без пересборки и без суточного счёта (T-20261111-16)
      await writeRoomDraft(tx, id, { roomKey, panel: now.panel, srcId: now.srcId, anchor: now.anchor, name, kind, w: dims?.w ?? null,
        d: dims?.d ?? null, requestId: inp.request_id, contour });
      await checkDraftLimit(tx, id);
      await fonAfterSave(tx, id, job.bundle_version, text);      // «Сохранить» → фоновый пересчёт мебели (Ф8, выкл по умолчанию)
      return { ok: true, repeated: false, unchanged: false, edit: null, draft: true, ...(areaM2 !== undefined ? { areaM2 } : {}) };
    }
    const gate = await editGate(tx, id);
    if (!gate.ok) return gate;
    const edit = await queueEdit(tx, id, inp.request_id, job.bundle_version, gate.active);
    // старая страница (без `draft`): правка подтверждена сразу и едет с этой пересборкой; черновик этой комнаты (если был) она заменяет
    await tx.execute(sql`insert into trial_room_edits (job_id, room_key, panel, src_id, anchor, name, kind, w_cm, d_cm, contour, built, request_id,
          confirmed_at, rebuild_id)
        values (${id}, ${roomKey}, ${now.panel}, ${now.srcId}, ${JSON.stringify(now.anchor)}::jsonb, ${name}, ${kind},
          ${dims?.w ?? null}, ${dims?.d ?? null}, ${contour ? JSON.stringify(contour) : null}::jsonb, false, ${inp.request_id}, now(), ${edit.id})
        on conflict (job_id, room_key) do update set name = excluded.name, kind = excluded.kind, w_cm = excluded.w_cm, d_cm = excluded.d_cm,
          contour = excluded.contour, anchor = excluded.anchor, built = false, request_id = excluded.request_id, updated_at = now(), confirmed_at = now(),
          rebuild_id = excluded.rebuild_id, draft = null`);
    return { ok: true, repeated: false, unchanged: false, edit, ...(areaM2 !== undefined ? { areaM2 } : {}) };
  }).catch((e: unknown): RoomEditAsk => {
    if (e instanceof DraftLimit) return no(429, "draft_limit");
    throw e;
  });
}

/** Имя части Б по умолчанию, если страница не прислала `split.names` (страница шлёт RU/EN по языку тура). */
export const SPLIT_NAME_B = "Комната";

/** Прямоугольник комнаты из прочитанного охвата, масштабированный до построенных габаритов: контур комнаты, у которой его в плане нет. */
function rectOf(now: RoomNow): Pt[] {
  const { x, y, w, d } = now.orig;
  const rect: Pt[] = [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
  return Math.abs(now.w - w) < 1 && Math.abs(now.d - d) < 1 ? rect : scaleContour(rect, now.w, now.d);
}

/** Проёмы и охваты комнат панели из версии данных: проёмы — проверка «стена не поперёк двери», охваты — опорная рамка якоря новой комнаты. */
function panelGeom(bundle: unknown, panel: string): { openings: { c: Pt; widthCm: number }[]; boxes: Box[] } {
  const p = (bundle as Bundle)?.trial?.panels?.find((x) => x.id === panel) as
    { rooms?: PlanRoom[]; openings?: { c?: unknown; widthCm?: unknown }[] } | undefined;
  const openings = (p?.openings ?? []).flatMap((o) => Array.isArray(o.c) && o.c.length === 2 && Number.isFinite(o.c[0]) && Number.isFinite(o.c[1]) && typeof o.widthCm === "number"
    ? [{ c: [o.c[0], o.c[1]] as Pt, widthCm: o.widthCm }] : []);
  return { openings, boxes: (p?.rooms ?? []).filter((r) => r.bbox).map((r) => r.bbox) };
}

/** Разрез комнаты новой стеной (Z44 К9, `db/init/059`) — только черновик, одна транзакция под замком задания, обе строки или ни одной.
 *  Контур для разреза — тот, что видит страница: черновик комнаты, иначе подтверждённая правка, иначе прочитанный контур/охват. Часть А
 *  (бо́льшая) остаётся комнатой `room`: её правка пишется штатно (`writeRoomDraft` — имя, габариты, контур; всё, что стоит в комнате и
 *  привязано к её id, остаётся). Часть Б — новая строка `panel|s<request_id>` со своим `src_id`, контуром и `split` = {родитель, линия}; воркер
 *  создаёт из неё комнату в конце списка комнат панели (id прежних не сдвигаются) и полосу стены по линии. Коды 422: `split_bad` (линия
 *  не от стены до стены / вне комнаты), `split_small` (часть уже 50 см), `split_on_opening` (на конце линии дверь или окно). */
async function splitDraft(tx: Tx, id: string, inp: TrialRoomEditIn, now: RoomNow, bundle: unknown, version: number, text: string | null): Promise<RoomEditAsk> {
  const split = inp.split!;
  const roomKey = `${now.panel}|${now.srcId}`;
  const [prev] = await q<{ c: unknown }>(tx, sql`select coalesce(draft->'contour', contour) as c from trial_room_edits
      where job_id = ${id} and room_key = ${roomKey}`);
  const stored = Array.isArray(prev?.c) && prev!.c.length >= 3 ? (prev!.c as Pt[]) : null;
  const geom = panelGeom(bundle, now.panel);
  const read = now.contour && now.contour.length >= 3 ? now.contour : null;       // у прочитанной комнаты без контура в версии `[]`
  const res = splitContour(stored ?? read ?? rectOf(now), split.line, { openings: geom.openings });
  if (!res.ok) return no(422, res.error);
  const sameName = (split.names?.[0] ?? inp.name) === now.name || (split.names?.[0] ?? inp.name) === now.title;
  const nameA = (sameName ? now.name || now.title : split.names?.[0] ?? inp.name).slice(0, 60) || inp.name;
  const nameB = (split.names?.[1] ?? SPLIT_NAME_B).slice(0, 60);
  const kindA = sameName ? now.kind : roomKindOf(nameA);
  const kindB = roomKindOf(nameB) === "other" ? kindA : roomKindOf(nameB);      // часть спальни — спальня, пока человек не назвал её иначе
  const cA = res.a.map((p): [number, number] => [p[0], p[1]]), cB = res.b.map((p): [number, number] => [p[0], p[1]]);
  const chkA = checkContour(cA), chkB = checkContour(cB);
  if (!chkA.ok || !chkB.ok) return no(422, "split_bad");
  const srcB = `s${inp.request_id.slice(0, 8)}`;
  const keyB = `${now.panel}|${srcB}`;
  const bs = geom.boxes;
  const x0 = Math.min(...bs.map((b) => b.x)), y0 = Math.min(...bs.map((b) => b.y));
  const sx = Math.max(...bs.map((b) => b.x + b.w)) - x0 || 1, sy = Math.max(...bs.map((b) => b.y + b.d)) - y0 || 1;
  const anchorB = { x: +((chkB.bbox.x + chkB.bbox.w / 2 - x0) / sx).toFixed(4), y: +((chkB.bbox.y + chkB.bbox.d / 2 - y0) / sy).toFixed(4) };
  await writeRoomDraft(tx, id, { roomKey, panel: now.panel, srcId: now.srcId, anchor: now.anchor, name: nameA, kind: kindA,
    w: r1(chkA.bbox.w), d: r1(chkA.bbox.d), requestId: inp.request_id, contour: cA });
  await writeRoomDraft(tx, id, { roomKey: keyB, panel: now.panel, srcId: srcB, anchor: anchorB, name: nameB, kind: kindB,
    w: r1(chkB.bbox.w), d: r1(chkB.bbox.d), requestId: inp.request_id, contour: cB });
  await tx.execute(sql`update trial_room_edits set split = ${JSON.stringify({ of: roomKey, line: res.line })}::jsonb
      where job_id = ${id} and room_key = ${keyB}`);
  await checkDraftLimit(tx, id);
  await fonAfterSave(tx, id, version, text);
  return { ok: true, repeated: false, unchanged: false, edit: null, draft: true, areaM2: chkA.areaM2 };
}

const LIVING = new Set(["living", "bedroom"]);

/** Последняя жилая (гостиная/спальня, не лоджия) комната плана? Другие жилые считаются живыми, если на них нет черновика/правки `removed`;
 *  вид — как правил человек (строка правки), иначе как построено. */
async function isLastLiving(tx: Tx, id: string, now: RoomNow, parsed: unknown): Promise<boolean> {
  const me = `${now.panel}|${now.srcId}`;
  const rows = await q<{ room_key: string; kind: string | null; removed: boolean }>(tx, sql`select room_key, coalesce(draft->>'kind', kind) as kind,
      (removed or coalesce((draft->>'removed')::boolean, false)) as removed from trial_room_edits where job_id = ${id}`);
  const edit = new Map(rows.map((r) => [r.room_key, r]));
  const mine = edit.get(me)?.kind ?? now.kind;
  if (now.outdoor || !LIVING.has(mine)) return false;
  for (const p of (parsed as Bundle)?.trial?.panels ?? []) {
    for (const r of p.rooms ?? []) {
      if (!r || r.src_id === undefined || r.src_id === null) continue;
      const key = `${p.id}|${r.src_id}`, e = edit.get(key);
      if (key === me || e?.removed || (Array.isArray(r.flags) && r.flags.includes("outdoor"))) continue;
      if (LIVING.has(e?.kind ?? r.kind)) return false;
    }
  }
  return true;
}

/** Удаление комнаты целиком (лоджия/балкон — владелец TG 7357, любая — TG 7402/7408; `db/init/062`) — только черновик: строка комнаты с `removed`;
 *  проёмы комнаты снимает страница обычными правками проёмов (одним снимком с этой — Ctrl+Z возвращает всё разом); стены квартиры остаются.
 *  Последнюю жилую комнату (гостиную/спальню) удалить нельзя — 422 `last_room`. Имя, вид и габариты строки — как построено (по ним ничего
 *  не меняется: комнаты после удаления нет). */
async function removeDraft(tx: Tx, id: string, inp: TrialRoomEditIn, now: RoomNow, parsed: unknown, version: number, text: string | null): Promise<RoomEditAsk> {
  if (await isLastLiving(tx, id, now, parsed)) return no(422, "last_room");
  await writeRoomDraft(tx, id, { roomKey: `${now.panel}|${now.srcId}`, panel: now.panel, srcId: now.srcId, anchor: now.anchor,
    name: (now.name || now.title || inp.name).slice(0, 60) || inp.name, kind: now.kind, w: r1(now.w), d: r1(now.d), requestId: inp.request_id, removed: true });
  await checkDraftLimit(tx, id);
  await fonAfterSave(tx, id, version, text);
  return { ok: true, repeated: false, unchanged: false, edit: null, draft: true };
}

/** Можно ли поставить правку (комнаты или проёма, T-20261110-39 — та же пересборка `edit`): ждущая правка уже стоит — новая едет с ней
 *  (без второй работы и без счёта), другая активная — `busy`, суточный лимит пересборок `edit`. */
export async function editGate(tx: Tx, id: string): Promise<{ ok: true; active: { id: string } | null } | { ok: false; status: number; error: string }> {
  const [active] = await q<{ id: string; kind: string; status: string }>(tx, sql`select id, kind, status from trial_rebuilds
      where job_id = ${id} and status in ('queued', 'running')`);
  if (active && !(active.kind === "edit" && active.status === "queued")) return { ok: false, status: 409, error: "busy" };
  if (!active) {
    const [day] = await q<{ n: number }>(tx, sql`select count(*)::int as n from trial_rebuilds
        where job_id = ${id} and kind = 'edit' and created_at > now() - interval '24 hours' and not coalesce((progress->>'fon')::boolean, false)`);   // фоновые по «Сохранить» (Ф8) — не счёт правок
    if ((day?.n ?? 0) >= TRIAL_ROOM_EDIT_LIMITS.day) return { ok: false, status: 429, error: "edit_limit" };
  }
  return { ok: true, active: active ? { id: active.id } : null };
}

/** Пересборка `edit` под принятую правку: ждущая (`editGate`) — она и есть, иначе новая строка. */
export async function queueEdit(tx: Tx, id: string, requestId: string, version: number, active: { id: string } | null): Promise<{ id: string; status: string }> {
  if (active) {
    // номер правки, что поехала с ждущей пересборкой, — в её журнал (`progress.seen`): строка комнаты/проёма его затрёт следующей правкой, а
    // повтор этого нажатия должен остаться повтором (`seenRequest`, Z4391); храним последние 200 — больше правок на одну пересборку не бывает
    await tx.execute(sql`update trial_rebuilds set progress = jsonb_set(coalesce(progress, '{}'::jsonb), '{seen}',
        (case when jsonb_array_length(coalesce(progress->'seen', '[]'::jsonb)) >= 200 then coalesce(progress->'seen', '[]'::jsonb) - 0
          else coalesce(progress->'seen', '[]'::jsonb) end) || to_jsonb(${requestId}::text)) where id = ${active.id}`);
    return { id: active.id, status: "queued" };
  }
  const rid = randomToken();
  await tx.execute(sql`insert into trial_rebuilds (id, job_id, request_id, rooms, base_version, kind)
      values (${rid}, ${id}, ${requestId}, '[]'::jsonb, ${version}, 'edit')`);
  return { id: rid, status: "queued" };
}
