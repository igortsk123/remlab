// Контур правленой комнаты на плане тура (план try-redaktor-plana-01, S4; `db/init/055-trial-room-contour.sql`): тяга общей стены на странице
// даёт комнате новый контур, сервер проверяет его и считает охват и площадь САМ (числам клиента не верит). Чистые функции, без БД.
// Площадь одна на весь продукт: прямоугольник (площадь контура = Ш × Д охвата в пределах `rect_tol`) — Ш × Д до сотых (S3 остаётся частным
// случаем), любая другая форма — площадь многоугольника (формула Гаусса). Та же формула — в `tools/floorplan/room_edits.py:area_m2` и на
// странице (`tools/scout/flat215-demo/index.html:trContourArea`); пороги — `tools/scout/rules/plan-editor.json` (у каждого `_why`).

import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";

export type Pt = [number, number];
export type Box = { x: number; y: number; w: number; d: number };
export type ContourLimits = { side_min_cm: number; side_max_cm: number; contour_max_vertices: number; rect_tol: number };
export type ContourCheck =
  | { ok: true; bbox: Box; areaM2: number }
  | { ok: false; error: "bad_contour" | "side_min" | "side_max" };

/** Ребро короче 1 см — одна и та же точка дважды (вырожденный контур); «ребро не короче `wall_gap_cm`» проверяет страница при тяге. */
export const EDGE_MIN_CM = 1;
const r1 = (v: number) => Math.round(v * 10) / 10;
const r2 = (v: number) => Math.round(v * 100) / 100;

export const contourLimits = (): ContourLimits => ({
  side_min_cm: PLAN_EDITOR.side_min_cm, side_max_cm: PLAN_EDITOR.side_max_cm,
  contour_max_vertices: PLAN_EDITOR.contour_max_vertices, rect_tol: PLAN_EDITOR.rect_tol,
});

export function boxOf(c: readonly Pt[]): Box {
  const xs = c.map((p) => p[0]), ys = c.map((p) => p[1]);
  const x = Math.min(...xs), y = Math.min(...ys);
  return { x: r1(x), y: r1(y), w: r1(Math.max(...xs) - x), d: r1(Math.max(...ys) - y) };
}

/** Площадь многоугольника, см² (без знака). */
export function polyAreaCm2(c: readonly Pt[]): number {
  let s = 0;
  for (let i = 0; i < c.length; i++) { const a = c[i]!, b = c[(i + 1) % c.length]!; s += a[0] * b[1] - b[0] * a[1]; }
  return Math.abs(s) / 2;
}

/** Площадь комнаты для показа, м² до сотых: прямоугольник — Ш × Д охвата, иначе — по контуру. Одна формула для окна, плана и сервера. */
export function contourAreaM2(c: readonly Pt[], rectTol = PLAN_EDITOR.rect_tol): number {
  const b = boxOf(c), poly = polyAreaCm2(c), rect = b.w * b.d;
  return r2((rect > 0 && Math.abs(poly - rect) <= rectTol * rect ? rect : poly) / 1e4);
}

const cross = (o: Pt, a: Pt, b: Pt) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);
/** Отрезки a–b и c–d пересекаются (касание концом — тоже). */
function segsCross(a: Pt, b: Pt, c: Pt, d: Pt): boolean {
  const d1 = cross(c, d, a), d2 = cross(c, d, b), d3 = cross(a, b, c), d4 = cross(a, b, d);
  if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) return true;
  const on = (p: Pt, q: Pt, r: Pt) => Math.min(p[0], q[0]) <= r[0] && r[0] <= Math.max(p[0], q[0]) && Math.min(p[1], q[1]) <= r[1] && r[1] <= Math.max(p[1], q[1]);
  return (d1 === 0 && on(c, d, a)) || (d2 === 0 && on(c, d, b)) || (d3 === 0 && on(a, b, c)) || (d4 === 0 && on(a, b, d));
}

/** Контур годится как контур комнаты: вершин 3…`contour_max_vertices`, числа конечные, нет повторных точек подряд, площадь > 0, стороны не
 *  пересекаются, охват каждой стороной в `side_min_cm`…`side_max_cm`. → охват и площадь; иначе код причины (`bad_contour` / `side_min` / `side_max`). */
export function checkContour(c: readonly Pt[], lim: ContourLimits = contourLimits()): ContourCheck {
  const n = c.length;
  if (n < 3 || n > lim.contour_max_vertices) return { ok: false, error: "bad_contour" };
  if (c.some((p) => !Array.isArray(p) || p.length !== 2 || !Number.isFinite(p[0]) || !Number.isFinite(p[1]))) return { ok: false, error: "bad_contour" };
  for (let i = 0; i < n; i++) {
    const a = c[i]!, b = c[(i + 1) % n]!;
    if (Math.hypot(b[0] - a[0], b[1] - a[1]) < EDGE_MIN_CM) return { ok: false, error: "bad_contour" };
  }
  if (polyAreaCm2(c) <= 0) return { ok: false, error: "bad_contour" };
  for (let i = 0; i < n; i++) {
    for (let j = i + 1; j < n; j++) {
      if (j === i + 1 || (i === 0 && j === n - 1)) continue;        // соседние стороны делят вершину
      if (segsCross(c[i]!, c[(i + 1) % n]!, c[j]!, c[(j + 1) % n]!)) return { ok: false, error: "bad_contour" };
    }
  }
  const bbox = boxOf(c);
  if (bbox.w < lim.side_min_cm || bbox.d < lim.side_min_cm) return { ok: false, error: "side_min" };
  if (bbox.w > lim.side_max_cm || bbox.d > lim.side_max_cm) return { ok: false, error: "side_max" };
  return { ok: true, bbox, areaM2: contourAreaM2(c, lim.rect_tol) };
}

/** Контур, масштабированный по осям до охвата `w` × `d` от центра прежнего охвата (так же, как `tools/floorplan/room_edits.py:_scaled`). */
export function scaleContour(c: readonly Pt[], w: number, d: number): Pt[] {
  const b = boxOf(c);
  if (!(b.w > 0) || !(b.d > 0)) return c.map((p): Pt => [p[0], p[1]]);
  const cx = b.x + b.w / 2, cy = b.y + b.d / 2, sx = w / b.w, sy = d / b.d;
  return c.map((p): Pt => [r1(cx + (p[0] - cx) * sx), r1(cy + (p[1] - cy) * sy)]);
}

/** Тот же контур с точностью до `tolCm` по каждой вершине (порядок и число вершин те же) — «правки нет». */
export function sameContour(a: readonly Pt[] | null | undefined, b: readonly Pt[] | null | undefined, tolCm = 0.5): boolean {
  if (!a || !b || a.length !== b.length) return false;
  return a.every((p, i) => Math.abs(p[0] - b[i]![0]) <= tolCm && Math.abs(p[1] - b[i]![1]) <= tolCm);
}
