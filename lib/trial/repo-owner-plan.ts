// Что рисует правка окон и дверей владельца на странице итога Э4 (план try-skvoznoy-02, срез С4; T-try-S4): панели плана из текущей версии
// данных (`trial.panels` сборки — те же стены, комнаты и проёмы с ключами, что видит 3D и что проверяет `panelNow` при сохранении),
// площади комнат из плана для 3D (`<id>.plan.json`: `room.area` воркер ставит «внутри стен» — `tools/floorplan/plan_edits.py:fill_areas`;
// одно число и в 2D, и в Planwalk), размер листа разбора (рамка панели `sheet` — в его пикселях) и ход последней пересборки `edit`.

import { sql } from "drizzle-orm";
import type { TrialOwnerPanel, TrialOwnerPlanView } from "@/contracts/trial";
import { readBundle } from "@/lib/trial/bundle";
import { trialDir } from "@/lib/trial/config";
import { readPlanText } from "@/lib/trial/repo-plan";
import { jsonOf, rows } from "@/lib/trial/sql";

type Pt = [number, number];
const UNIT: Record<string, number> = { cm: 1, m: 100, mm: 0.1 };
const KINDS = new Set(["door", "window", "opening"]);

type PlanWall = TrialOwnerPanel["walls"][number];
export type PlanFacts = { areas: Map<string, number>; walls: Map<string, PlanWall[]> };
const THICK_CM: Record<string, number> = { exterior: 30, interior: 12, partition: 8 };   // = plan_to_result.thick_cm / plan_edits.THICK_CM

/** Из плана для 3D: площади комнат (м², по id комнаты результата `p{i}-r{j}` — как `plan_edits.room_areas`) и стены панели `p{i}` в см
 *  (ось, толщина своя или по виду, наружная). Кривой план — пусто (страница рисует без стен и площадей не выдумывает). */
export function planFacts(text: string | null): PlanFacts {
  const out: PlanFacts = { areas: new Map(), walls: new Map() };
  if (!text) return out;
  type W = { from?: unknown; to?: unknown; thickness?: unknown; kind?: unknown };
  let plan: { units?: unknown; levels?: { rooms?: { area?: unknown }[]; walls?: W[] }[] };
  try { plan = JSON.parse(text) as typeof plan; } catch { return out; }
  const k = UNIT[String(plan?.units ?? "m")] ?? 100;
  (Array.isArray(plan?.levels) ? plan.levels : []).forEach((lv, i) => {
    (Array.isArray(lv?.rooms) ? lv.rooms : []).forEach((r, j) => {
      const a = Number(r?.area);
      if (Number.isFinite(a) && a > 0) out.areas.set(`p${i}-r${j}`, Math.round((a * k * k) / 1e2) / 1e2);
    });
    const ws = (Array.isArray(lv?.walls) ? lv.walls : []).flatMap((w): PlanWall[] => {
      const a = pt(w?.from), b = pt(w?.to);
      if (!a || !b) return [];
      const A: Pt = [a[0] * k, a[1] * k], B: Pt = [b[0] * k, b[1] * k];
      if (Math.hypot(B[0] - A[0], B[1] - A[1]) < 1) return [];
      const own = Number(w.thickness);
      return [{ a: A, b: B, t: own > 0 ? own * k : (THICK_CM[String(w.kind)] ?? 12), exterior: w.kind === "exterior" }];
    });
    out.walls.set(`p${i}`, ws);
  });
  return out;
}

const pt = (v: unknown): Pt | null => (Array.isArray(v) && v.length >= 2 && Number.isFinite(+v[0]) && Number.isFinite(+v[1]) ? [+v[0], +v[1]] : null);

/** Панели сборки → то, что нужно странице (лишнее — товары, флаги — не уходит). Проём без ключа — `s<номер>`, как у `panelNow`. */
export function ownerPanels(bundle: unknown, plan: PlanFacts): TrialOwnerPanel[] {
  const ps = (bundle as { trial?: { panels?: unknown[] } })?.trial?.panels;
  if (!Array.isArray(ps)) return [];
  return ps.flatMap((raw): TrialOwnerPanel[] => {
    const p = raw as { id?: unknown; title?: unknown; sheet?: { x0?: unknown; y0?: unknown; pxPerCm?: unknown; h?: unknown }; rooms?: unknown[];
      openings?: unknown[] };
    if (typeof p?.id !== "string") return [];
    const s = p.sheet;
    // `h` — найденное положение плана на листе (T-20261202-6): 9 конечных чисел или поля нет (кривое — как будто его нет)
    const h = Array.isArray(s?.h) && s.h.length === 9 && s.h.every((v) => typeof v === "number" && Number.isFinite(v)) ? (s.h as number[]) : null;
    const sheet = s && Number.isFinite(Number(s.x0)) && Number.isFinite(Number(s.y0)) && Number(s.pxPerCm) > 0
      ? { x0: Number(s.x0), y0: Number(s.y0), pxPerCm: Number(s.pxPerCm), ...(h ? { h } : {}) } : null;
    const rooms = (p.rooms ?? []).flatMap((x) => {
      const r = x as { id?: unknown; src_id?: unknown; name?: unknown; contour?: unknown[] };
      const contour = (Array.isArray(r?.contour) ? r.contour : []).map(pt).filter((q): q is Pt => !!q);
      if (typeof r?.id !== "string" || contour.length < 3) return [];
      const srcId = String(r.src_id ?? "");
      return [{ id: r.id, srcId, name: typeof r.name === "string" ? r.name : "", contour, areaM2: plan.areas.get(srcId) ?? null }];
    });
    const walls = plan.walls.get(p.id) ?? [];
    const openings = (p.openings ?? []).flatMap((x, i) => {
      const o = x as { key?: unknown; kind?: unknown; c?: unknown; widthCm?: unknown; exterior?: unknown; leaves?: unknown; swing?: { n?: unknown; h?: unknown } };
      const c = pt(o?.c);
      if (!c || !(Number(o.widthCm) > 0) || !KINDS.has(String(o.kind))) return [];
      const sn = pt(o.swing?.n), sh = pt(o.swing?.h);                // сторона открывания двери (T-20261202-1, ц4): кривое поле — как будто его нет
      return [{ key: typeof o.key === "string" ? o.key : `s${i}`, kind: String(o.kind) as "door" | "window" | "opening", c,
        widthCm: Number(o.widthCm), exterior: o.exterior === true, ...(o.leaves === 2 ? { leaves: 2 as const } : {}),
        ...(sn ? { swing: { n: sn, ...(sh ? { h: sh } : {}) } } : {}) }];
    });
    return [{ id: p.id, title: typeof p.title === "string" ? p.title : null, sheet, rooms, walls, openings }];
  });
}

/** Вид для страницы владельца; нет задания, надгробие, не готово — null. */
export async function ownerPlanView(id: string, dir = trialDir()): Promise<TrialOwnerPlanView | null> {
  const [j] = await rows<{ status: string; bundle_version: number; result: unknown }>(sql`select status, bundle_version, result from trial_jobs
      where id = ${id}`);
  if (!j || j.status !== "done") return null;
  const text = j.bundle_version > 0 ? await readBundle(dir, id, j.bundle_version) : null;
  let bundle: unknown = null;
  try { bundle = text === null ? null : JSON.parse(text); } catch { bundle = null; }
  const src = (jsonOf<{ source?: { imageW?: unknown; imageH?: unknown } }>(j.result) ?? {}).source;
  const sheetSize = Number(src?.imageW) > 0 && Number(src?.imageH) > 0 ? { w: Number(src?.imageW), h: Number(src?.imageH) } : null;
  const [rb] = await rows<{ id: string; status: "queued" | "running" | "done" | "failed"; error_code: string | null }>(sql`select id, status,
      error_code from trial_rebuilds where job_id = ${id} and kind = 'edit' order by created_at desc, id desc limit 1`);
  return {
    version: j.bundle_version,
    sheetSize,
    panels: ownerPanels(bundle, planFacts(await readPlanText(id, dir))),
    rebuild: rb ? { id: rb.id, state: rb.status, error: rb.error_code } : null,
  };
}
