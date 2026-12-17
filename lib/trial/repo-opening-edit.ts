// Окна и двери агента на плане тура пробы (план trial-room-edit-01, Е4; `db/init/029-trial-opening-edits.sql`; T-20261110-39). Порядок —
// как у правки комнаты (`repo-room-edit.ts`), под блокировкой строки задания: ключ → повтор `request_id` → задание готово → версия
// данных та, что видит страница (иначе `stale`) → панель и проёмы есть в этой версии → что изменилось (меньше 1 см и тот же тип —
// без правки; ничего — `unchanged`, без работы) → пересборка `edit` (`editGate`: ждущая забирает, другая активная — `busy`, лимит суток)
// → строки правок (одна на проём, новая заменяет) → пересборка. Черновик (`draft: true`, T-20261111-16; `repo-draft.ts`): без пересборки,
// счёта и `busy`; проём из тела, равный построенному, снимает свой черновик.

import { sql } from "drizzle-orm";
import { TRIAL_DOOR_CM, type TrialOpeningEditIn, type TrialOpeningKind, type TrialOwnerOpeningEditIn } from "@/contracts/trial";
import { db } from "@/lib/db";
import { readBundle } from "@/lib/trial/bundle";
import { trialDir } from "@/lib/trial/config";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { fonAfterSave } from "@/lib/trial/fon-save";
import { checkDraftLimit, DraftLimit, dropOpeningDraft, seenRequest, writeOpeningDraft } from "@/lib/trial/repo-draft";
import { q, type Tx } from "@/lib/trial/repo-rebuild";
import { jsonOf } from "@/lib/trial/sql";
import { editGate, queueEdit, type RoomEditAsk } from "@/lib/trial/repo-room-edit";

/** Проёмов-правок на задание всего (добавленные + правленые распознанные): больше — `too_many`. */
export const OPENING_EDITS_MAX = 120;
/** Центр проёма — не дальше этого от охвата комнат панели (см). */
const BOX_PAD_CM = 100;

/** Стена проёма — ребро контура комнаты не дальше этого от центра (см; = `rules/trial-room.json:opening_near_cm`, допуск оси стены). */
const WALL_NEAR_CM = 35;

type Pt = [number, number];
type PageOpening = { kind?: string; c?: Pt; widthCm?: number; key?: string; srcC?: Pt };
type PlanRoom = { bbox?: { x: number; y: number; w: number; d: number }; contour?: Pt[]; src_id?: unknown };
/** Контуры комнат панели, которых в опубликованной версии ещё нет (тяга стены, S4: черновик или подтверждённая, но не собранная правка),
 *  по id комнаты прочитанного плана (`src_id`): стена, на которую страница ставит проём, уже на новом месте. */
export type ContourOver = ReadonlyMap<string, Pt[]>;
type Bundle = { trial?: { panels?: { id: string; rooms?: PlanRoom[]; openings?: PageOpening[] }[] } };
/** Проём панели в версии данных: ключ страницы, тип, центр, ширина и центр как прочитан (у распознанного). */
export type OpeningNow = { key: string; kind: string; c: Pt; w: number; srcC: Pt | null };
/** `edges` — рёбра контуров комнат панели (стены, на которые страница ставит проём; S2: ширина ≤ длины стены). */
export type PanelNow = { openings: OpeningNow[]; box: { x0: number; y0: number; x1: number; y1: number }; edges?: [Pt, Pt][];
  /** панель читалась с неподтверждёнными контурами комнат: сдвинутый проём проверяется на длину стены, как поставленный заново */
  pulled?: boolean };
export type OpeningRow = { key: string; srcIdx: number | null; srcC: Pt | null; kind: TrialOpeningKind; c: Pt; w: number; removed: boolean };
/** Отказ правки проёма (422): `bad_opening` — проёма нет / центр вне плана; `door_width` — дверь вне `TRIAL_DOOR_CM`; `wall_short` — шире стены. */
export type OpeningRefusal = "bad_opening" | "door_width" | "wall_short";

function segDist(p: Pt, a: Pt, b: Pt): number {
  const dx = b[0] - a[0], dy = b[1] - a[1], L = dx * dx + dy * dy;
  const t = L ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L)) : 0;
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
}

/** Самая длинная стена у центра проёма (см) или null — у центра нет ребра контура (старая сборка без контуров — не проверяем). */
export function wallLenAt(now: PanelNow, c: Pt): number | null {
  const near = (now.edges ?? []).filter(([a, b]) => segDist(c, a, b) <= WALL_NEAR_CM);
  return near.length ? Math.max(...near.map(([a, b]) => Math.hypot(b[0] - a[0], b[1] - a[1]))) : null;
}

const no = (status: number, error: string, version?: number): RoomEditAsk => ({ ok: false, status, error, ...(version !== undefined ? { version } : {}) });

/** Панель плана в версии данных → её проёмы с ключами (у сборки без правок проёмов ключа нет — `s<номер>`) и охват комнат. */
export function panelNow(bundle: unknown, panel: string, over?: ContourOver): PanelNow | null {
  const p0 = (bundle as Bundle)?.trial?.panels?.find((x) => x.id === panel);
  // комната с неподтверждённым контуром: контур и охват — новые (проёмы страница ставит по ним)
  const has = (r: PlanRoom) => r.src_id !== undefined && r.src_id !== null && !!over?.has(String(r.src_id));
  const pulled = !!p0 && (p0.rooms ?? []).some(has);
  const p = p0 && pulled ? { ...p0, rooms: (p0.rooms ?? []).map((r): PlanRoom => {
    const c = has(r) ? over?.get(String(r.src_id)) : undefined;
    if (!c) return r;
    const xs = c.map((v) => v[0]), ys = c.map((v) => v[1]), x = Math.min(...xs), y = Math.min(...ys);
    return { ...r, contour: c, bbox: { x, y, w: Math.max(...xs) - x, d: Math.max(...ys) - y } };
  }) } : p0;
  const bs = (p?.rooms ?? []).map((r) => r.bbox).filter((b): b is NonNullable<PlanRoom["bbox"]> => !!b);
  if (!p || !bs.length) return null;
  const openings = (p.openings ?? []).flatMap((o, i): OpeningNow[] => {
    if (!Array.isArray(o.c) || !(Number(o.widthCm) > 0)) return [];
    const key = typeof o.key === "string" ? o.key : `s${i}`;
    return [{ key, kind: String(o.kind), c: [+o.c[0], +o.c[1]], w: +Number(o.widthCm), srcC: key.startsWith("s") ? (o.srcC ?? [+o.c[0], +o.c[1]]) : null }];
  });
  const edges = (p.rooms ?? []).flatMap((r): [Pt, Pt][] => {
    const P = Array.isArray(r.contour) ? r.contour.filter((v) => Array.isArray(v) && v.length >= 2) : [];
    return P.length >= 3 ? P.map((v, i): [Pt, Pt] => {
      const n = P[(i + 1) % P.length] ?? v;
      return [[+v[0], +v[1]], [+n[0], +n[1]]];
    }) : [];
  });
  return { openings, edges, ...(pulled ? { pulled } : {}), box: { x0: Math.min(...bs.map((b) => b.x)), y0: Math.min(...bs.map((b) => b.y)),
    x1: Math.max(...bs.map((b) => b.x + b.w)), y1: Math.max(...bs.map((b) => b.y + b.d)) } };
}

/** Правки страницы → строки таблицы (только изменённые) или отказ (`OpeningRefusal`). Пределы (S2 плана try-redaktor-plana-01, TG 2372)
 *  — только у того, что человек поставил или растянул: дверь — `TRIAL_DOOR_CM` (распознанную дверь 184 см можно сдвинуть или снять, не
 *  растягивая; шире — «сделайте проём»), любой вид — не шире стены у центра (+1 см на округление). Окну и проёму своих границ нет. */
export function openingRows(now: PanelNow, ops: TrialOpeningEditIn["ops"]): OpeningRow[] | OpeningRefusal {
  const out: OpeningRow[] = [];
  const { x0, y0, x1, y1 } = now.box;
  for (const op of ops) {
    const cur = now.openings.find((o) => o.key === op.key);
    if (op.key.startsWith("s") && !cur) return "bad_opening";
    const [x, y] = op.c;
    if (x < x0 - BOX_PAD_CM || x > x1 + BOX_PAD_CM || y < y0 - BOX_PAD_CM || y > y1 + BOX_PAD_CM) return "bad_opening";
    if (!cur && op.removed) continue;                                           // свой новый, снятый до сохранения — нечего писать
    // снятый — центр как в сборке (у него стоит мебель, эти комнаты и пересобрать), не где его бросили перед «Удалить»
    const c: Pt = op.removed && cur ? cur.c : [Math.round(x * 10) / 10, Math.round(y * 10) / 10], w = Math.round(op.w_cm);
    if (cur && !op.removed && cur.kind === op.kind && Math.hypot(cur.c[0] - c[0], cur.c[1] - c[1]) < 1 && Math.abs(cur.w - w) < 1) continue;
    const sized = !op.removed && (!cur || Math.abs(cur.w - w) >= 1 || cur.kind !== op.kind);   // ширину или вид задал человек
    if (sized && op.kind === "door" && (w < TRIAL_DOOR_CM.min || w > TRIAL_DOOR_CM.max)) return "door_width";
    // стену тянули (S4): проём, поехавший с ней, должен влезть на сдвинутую стену — иначе «не влезает» (`wall_short`), а не молчаливая потеря
    const moved = !!cur && !op.removed && Math.hypot(cur.c[0] - c[0], cur.c[1] - c[1]) >= 1;
    const wall = sized || (now.pulled && moved) ? wallLenAt(now, c) : null;
    if (wall !== null && w > wall + 1) return "wall_short";
    const src = op.key.startsWith("s");
    out.push({ key: op.key, srcIdx: src ? Number(op.key.slice(1)) : null, srcC: src ? (cur?.srcC ?? null) : null, kind: op.kind, c, w,
      removed: op.removed });
  }
  return out;
}

/** Кто правит: агент своим ключом `k` (тур; черновик можно) или владелец (С4, страница итога Э4: ключ `o` проверил маршрут, черновика нет —
 *  каждое «Сохранить» сразу пересборка). */
export type OpeningAuth = { k: string } | { owner: true };
type OpeningAsk = TrialOwnerOpeningEditIn & { draft?: boolean };

export async function askOpeningEdit(id: string, inp: TrialOpeningEditIn, dir?: string): Promise<RoomEditAsk>;
export async function askOpeningEdit(id: string, inp: OpeningAsk, dir: string | undefined, auth: OpeningAuth): Promise<RoomEditAsk>;
export async function askOpeningEdit(id: string, raw: OpeningAsk & { k?: string }, dir = trialDir(), auth?: OpeningAuth): Promise<RoomEditAsk> {
  const who: OpeningAuth = auth ?? { k: raw.k ?? "" };
  const inp: OpeningAsk = "owner" in who ? { ...raw, draft: false } : raw;
  return db().transaction(async (tx): Promise<RoomEditAsk> => {
    const [job] = await q<{ status: string; edit_key_hash: string | null; bundle_version: number; past_term: boolean }>(tx, sql`select status,
        edit_key_hash, bundle_version, coalesce(result_expires_at < now(), false) as past_term from trial_jobs where id = ${id} for update`);
    if (!job) return no(404, "not_found");
    if (job.status === "expired" || job.past_term) return no(410, "expired");
    if ("k" in who && !editKeyMatches(who.k, job.edit_key_hash)) return no(403, "forbidden");
    if (await seenRequest(tx, "opening", id, inp.request_id)) {
      if (inp.draft) return { ok: true, repeated: true, unchanged: false, edit: null, draft: true };
      const [last] = await q<{ id: string; status: string }>(tx, sql`select id, status from trial_rebuilds where job_id = ${id} and kind = 'edit'
          order by created_at desc, id desc limit 1`);
      return { ok: true, repeated: true, unchanged: false, edit: last ?? null };
    }
    if (job.status !== "done") return no(409, "not_ready");
    if (job.bundle_version !== inp.base_version) return no(409, "stale", job.bundle_version);
    const text = await readBundle(dir, id, job.bundle_version);
    let now: PanelNow | null = null;
    const over = await pulledContours(tx, id, inp.panel);
    try { now = text === null ? null : panelNow(JSON.parse(text), inp.panel, over); } catch { now = null; }
    if (!now) return no(422, "bad_opening");
    const rows = openingRows(now, inp.ops);
    if (typeof rows === "string") return no(422, rows);
    if (inp.draft) {                                         // черновик: без пересборки и без суточного счёта (T-20261111-16)
      // свой проём (`u…`), подтверждённый, но в сборку ещё не вошедший (в версии его нет), сняли: черновик «снят» на его строку —
      // «Подтвердить» уберёт строку целиком (`confirmDrafts`), иначе он построился бы (T-20261111-16/2)
      const inBuild = new Set(now.openings.map((x) => x.key));
      for (const op of inp.ops.filter((o) => o.removed && o.key.startsWith("u") && !inBuild.has(o.key))) {
        const [u] = await q<{ kind: TrialOpeningKind; c: unknown; width_cm: number }>(tx, sql`select kind, c, width_cm from trial_opening_edits
            where job_id = ${id} and op_key = ${`${inp.panel}|${op.key}`} and confirmed_at is not null and not built`);
        if (u) rows.push({ key: op.key, srcIdx: null, srcC: null, kind: u.kind, c: jsonOf<Pt>(u.c), w: u.width_cm, removed: true });
      }
      const changed = new Set(rows.map((r) => r.key));
      for (const op of inp.ops) if (!changed.has(op.key)) await dropOpeningDraft(tx, id, inp.panel, op.key);   // вернули к построенному
      for (const r of rows) await writeOpeningDraft(tx, id, inp.panel, r, inp.request_id);
      await checkOpeningsMax(tx, id);
      await checkDraftLimit(tx, id);
      await fonAfterSave(tx, id, job.bundle_version, text);   // «Сохранить» → фоновый пересчёт мебели (Ф8, выкл по умолчанию)
      return rows.length ? { ok: true, repeated: false, unchanged: false, edit: null, draft: true }
        : { ok: true, repeated: false, unchanged: true, edit: null };
    }
    if (!rows.length) return { ok: true, repeated: false, unchanged: true, edit: null };
    const gate = await editGate(tx, id);
    if (!gate.ok) return gate;
    const edit = await queueEdit(tx, id, inp.request_id, job.bundle_version, gate.active);
    // старая страница (без `draft`): правки подтверждены сразу и едут с этой пересборкой; черновик того же проёма они заменяют
    for (const r of rows) {
      await tx.execute(sql`insert into trial_opening_edits (job_id, op_key, panel, src_idx, src_c, kind, c, width_cm, removed, built, request_id,
            confirmed_at, rebuild_id)
          values (${id}, ${`${inp.panel}|${r.key}`}, ${inp.panel}, ${r.srcIdx}, ${r.srcC ? JSON.stringify(r.srcC) : null}::jsonb, ${r.kind},
            ${JSON.stringify(r.c)}::jsonb, ${r.w}, ${r.removed}, false, ${inp.request_id}, now(), ${edit.id})
          on conflict (job_id, op_key) do update set kind = excluded.kind, c = excluded.c, width_cm = excluded.width_cm,
            removed = excluded.removed, built = false, request_id = excluded.request_id, updated_at = now(), confirmed_at = now(),
            rebuild_id = excluded.rebuild_id, draft = null`);
    }
    await checkOpeningsMax(tx, id);
    return { ok: true, repeated: false, unchanged: false, edit };
  }).catch((e: unknown): RoomEditAsk => {
    if (e instanceof TooMany) return no(422, "too_many");
    if (e instanceof DraftLimit) return no(429, "draft_limit");
    throw e;
  });
}

/** Контуры комнат панели из правок, что в опубликованную версию ещё не вошли (черновик или подтверждённая, но не собранная): в той же
 *  транзакции, что и правка проёма. Черновик — полное состояние комнаты (нет ключа контура — тяги нет), иначе — столбец `contour`. */
async function pulledContours(tx: Tx, id: string, panel: string): Promise<ContourOver> {
  const rs = await q<{ src_id: string; c: unknown }>(tx, sql`select src_id, case when draft is not null then draft->'contour' else contour end as c
      from trial_room_edits where job_id = ${id} and panel = ${panel} and (draft is not null or not built)`);
  const out = new Map<string, Pt[]>();
  for (const r of rs) {
    const c = typeof r.c === "string" ? jsonOf<unknown>(r.c) : r.c;
    if (Array.isArray(c) && c.length >= 3 && c.every((p) => Array.isArray(p) && p.length === 2 && Number.isFinite(p[0]) && Number.isFinite(p[1])))
      out.set(String(r.src_id), c.map((p): Pt => [Number(p[0]), Number(p[1])]));
  }
  return out;
}

async function checkOpeningsMax(tx: Tx, id: string): Promise<void> {
  const [n] = await q<{ n: number }>(tx, sql`select count(*)::int as n from trial_opening_edits where job_id = ${id}`);
  if ((n?.n ?? 0) > OPENING_EDITS_MAX) throw new TooMany();
}

/** Сверх `OPENING_EDITS_MAX` — откат всей транзакции (строки уже вставлены). */
class TooMany extends Error {}
