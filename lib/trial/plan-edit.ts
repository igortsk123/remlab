// Правка окон и дверей владельцем на странице итога Э4 — чистая логика (план try-skvoznoy-02, срез С4; T-try-S4; макет
// remlab-logs/try-s4-maket, правка тура `tools/scout/flat215-demo/index.html` `tro*`). Всё в см листа результата (`trial.panels`).
// Проём живёт на стене плана (ось a→b): `t` — центр вдоль стены, `w` — ширина. Стена проёма — ближайшая к его центру, как её выберет
// воркер, кладя правку в план для 3D (`tools/floorplan/plan_edits.py:_place`: своя стена, ≤ 60 см; окно — только на наружной).
// Проверяет `tests/unit/trial-plan-edit.test.ts`.

import { TRIAL_OPENING_CM_MAX, TRIAL_OPENING_CM_MIN, TRIAL_OPENING_OPS_MAX, type TrialOwnerPanel } from "@/contracts/trial";

export type Pt = [number, number];
export type Wall = TrialOwnerPanel["walls"][number];
export type Kind = "door" | "window" | "opening";
export type Geo = { a: Pt; b: Pt; u: Pt; n: Pt; L: number; t: number; exterior: boolean };
/** Проём на странице: `orig` — как в сборке (null — свой новый). */
export type Op = { key: string; kind: Kind; wall: number; t: number; w: number; orig: { wall: number; t: number; w: number } | null; removed: boolean; swing?: DoorSwing };
/** Как открывается дверь относительно её стены (T-20261202-1, ц4): `side` — знак к нормали стены `n` (куда уходит створка), `hinge` — конец проёма с петлёй
 *  (`a` — у начала стены a, `b` — у конца); нет `hinge` — петля у начала, как раньше. Нет `swing` у проёма — запасное правило `swingN` (старые задания). */
export type DoorSwing = { side: 1 | -1; hinge?: "a" | "b" };
export type OpOut = { key: string; kind: "door" | "window"; c: Pt; w_cm: number; removed: boolean };

/** Шаг кнопок ‹ › − + (см), ширина нового проёма, от угла стены не ближе (см), стена проёма — не дальше (см). */
export const STEP_CM = 10;
export const NEW_W: Record<"door" | "window", number> = { door: 80, window: 100 };
export const CORNER_CM = 10;
export const WALL_NEAR_CM = 60;
export const NAME: Record<Kind, string> = { door: "Дверь", window: "Окно", opening: "Проём" };

export function geo(w: Wall): Geo {
  const L = Math.hypot(w.b[0] - w.a[0], w.b[1] - w.a[1]) || 1;
  const u: Pt = [(w.b[0] - w.a[0]) / L, (w.b[1] - w.a[1]) / L];
  return { a: w.a, b: w.b, u, n: [-u[1], u[0]], L, t: w.t, exterior: w.exterior };
}
export const at = (g: Geo, s: number, k = 0): Pt => [g.a[0] + g.u[0] * s + g.n[0] * k, g.a[1] + g.u[1] * s + g.n[1] * k];

/** Расстояние от точки до оси стены и смещение проекции вдоль неё (0…L). */
export function near(p: Pt, g: Geo): { d: number; s: number } {
  const s = Math.max(0, Math.min(g.L, (p[0] - g.a[0]) * g.u[0] + (p[1] - g.a[1]) * g.u[1]));
  const q = at(g, s);
  return { d: Math.hypot(p[0] - q[0], p[1] - q[1]), s };
}

/** Ближайшая стена к точке (не короче `minL`); окну — только наружная. Нет ближе `WALL_NEAR_CM` — null. */
export function nearestWall(gs: Geo[], p: Pt, minL = 0, windowOnly = false): { wall: number; s: number } | null {
  let best: { wall: number; s: number; d: number } | null = null;
  for (let i = 0; i < gs.length; i++) {
    const g = gs[i]!;
    if (g.L < minL || (windowOnly && !g.exterior)) continue;
    const r = near(p, g);
    if (r.d <= WALL_NEAR_CM && (!best || r.d < best.d)) best = { wall: i, s: r.s, d: r.d };
  }
  return best ? { wall: best.wall, s: best.s } : null;
}

/** Ширина и центр в пределах стены: ширина 30…600 и не длиннее стены без углов, от углов — не ближе `CORNER_CM`. */
export function clampOn(L: number, t: number, w: number): { t: number; w: number } {
  const ww = Math.max(TRIAL_OPENING_CM_MIN, Math.min(TRIAL_OPENING_CM_MAX, L - 2 * CORNER_CM, w));
  const lo = CORNER_CM + ww / 2, hi = L - CORNER_CM - ww / 2;
  return { w: ww, t: hi < lo ? L / 2 : Math.max(lo, Math.min(hi, t)) };
}

/** Проёмы сборки → рабочая копия. Проём без стены рядом (так не бывает у плана Этажей) на рисунок не попадает — и править нечего. */
export function initOps(panel: TrialOwnerPanel): Op[] {
  const gs = panel.walls.map(geo);
  return panel.openings.flatMap((o): Op[] => {
    const hit = nearestWall(gs, o.c, Math.min(o.widthCm * 0.5, 60));
    if (!hit) return [];
    const swing = o.kind === "door" ? swingOf(gs[hit.wall]!, o.c, o.swing) : undefined;
    return [{ key: o.key, kind: o.kind, wall: hit.wall, t: hit.s, w: o.widthCm, orig: { wall: hit.wall, t: hit.s, w: o.widthCm }, removed: false, ...(swing ? { swing } : {}) }];
  });
}

/** Сторона открывания из итога (`openings[].swing`: `n` — единичный вектор створки, `h` — петля, см листа) → относительно стены проёма. Вектор вдоль стены (|n·нормаль| < 0,5)
 *  или поля нет — undefined (рисуем по запасному правилу); петля дальше 1 см от центра проёма вдоль стены даёт конец `a`/`b`, нет — петли в данных нет. */
export function swingOf(g: Geo, c: Pt, sw: { n: Pt; h?: Pt } | undefined): DoorSwing | undefined {
  if (!sw) return undefined;
  const d = sw.n[0] * g.n[0] + sw.n[1] * g.n[1];
  if (!(Math.abs(d) >= 0.5)) return undefined;
  const out: DoorSwing = { side: d > 0 ? 1 : -1 };
  if (sw.h) {
    const al = (sw.h[0] - c[0]) * g.u[0] + (sw.h[1] - c[1]) * g.u[1];
    if (Math.abs(al) >= 1) out.hinge = al < 0 ? "a" : "b";
  }
  return out;
}

export const isChanged = (o: Op): boolean =>
  !o.orig || o.removed || o.wall !== o.orig.wall || Math.abs(o.t - o.orig.t) > 0.5 || Math.abs(o.w - o.orig.w) > 0.5;
/** Правки, которые уйдут на сервер: тронутые, кроме своего нового, снятого до сохранения. */
export const touched = (ops: Op[]): Op[] => ops.filter((o) => isChanged(o) && !(!o.orig && o.removed));

export function moveBy(o: Op, gs: Geo[], d: number): Op {
  return { ...o, ...clampOn(gs[o.wall]!.L, o.t + d, o.w) };
}
export function widen(o: Op, gs: Geo[], dw: number): Op {
  return { ...o, ...clampOn(gs[o.wall]!.L, o.t, o.w + dw) };
}

/** Новый проём там, где нажали на стену; окно — только на наружной. Не та стена — null. */
export function addAt(gs: Geo[], wall: number, p: Pt, kind: "door" | "window", key: string): Op | null {
  const g = gs[wall];
  if (!g || (kind === "window" && !g.exterior)) return null;
  return { key, kind, wall, ...clampOn(g.L, near(p, g).s, NEW_W[kind]), orig: null, removed: false };
}

/** Тело «Сохранить»: правки кусками по `TRIAL_OPENING_OPS_MAX`; проём без двери/окна («проём») уходит дверью — как у тура. */
export function saveChunks(ops: Op[], gs: Geo[]): OpOut[][] {
  const out = touched(ops).map((o): OpOut => {
    const g = gs[o.wall]!;
    const c = at(g, o.t).map((v) => Math.round(v * 10) / 10) as Pt;
    return { key: o.key, kind: o.kind === "window" ? "window" : "door", c, w_cm: Math.round(o.w), removed: o.removed };
  });
  const parts: OpOut[][] = [];
  for (let i = 0; i < out.length; i += TRIAL_OPENING_OPS_MAX) parts.push(out.slice(i, i + TRIAL_OPENING_OPS_MAX));
  return parts;
}

/** Ключ своего нового проёма (`u<токен>`, как ждёт `trialOpeningOpIn`). */
export const newKey = (rnd: () => number = Math.random): string =>
  `u${Array.from({ length: 12 }, () => "abcdefghijklmnopqrstuvwxyz0123456789"[Math.floor(rnd() * 36)]).join("")}`;

// ── рисунок ──

export type Box = { x: number; y: number; w: number; h: number };
/** Рамка рисунка (viewBox): стены и комнаты панели с полем — снаружи стены помещается подпись ширины. У 2D и листа она одна (один масштаб). */
export function viewBox(panel: TrialOwnerPanel, pad = 130): Box {
  const pts = [...panel.walls.flatMap((w) => [w.a, w.b]), ...panel.rooms.flatMap((r) => r.contour)];
  if (!pts.length) return { x: 0, y: 0, w: 100, h: 100 };
  const xs = pts.map((p) => p[0]), ys = pts.map((p) => p[1]);
  const x0 = Math.min(...xs), y0 = Math.min(...ys);
  return { x: x0 - pad, y: y0 - pad, w: Math.max(...xs) - x0 + 2 * pad, h: Math.max(...ys) - y0 + 2 * pad };
}
export const centerOf = (b: Box): Pt => [b.x + b.w / 2, b.y + b.h / 2];

/** Куда открывается дверь: на наружной стене — внутрь квартиры, на перегородке — от середины квартиры. */
export function swingN(g: Geo, t: number, cen: Pt): Pt {
  const m = at(g, t);
  const toC = (cen[0] - m[0]) * g.n[0] + (cen[1] - m[1]) * g.n[1] >= 0 ? 1 : -1;
  const s = g.exterior ? toC : -toC;
  return [g.n[0] * s, g.n[1] * s];
}

/** Дуга двери на плане — ОДНО правило стороны (T-20261202-1, ц4): с листа или по правилу из итога (`o.swing`: сторона и петля относительно стены), нет поля — запасное
 *  `swingN` с петлёй у начала. → петля, конец створки в открытом положении, закрытое положение, направление створки `nn`, флаг дуги SVG. */
export function doorArc(g: Geo, o: { t: number; w: number; swing?: DoorSwing }, cen: Pt): { hinge: Pt; leaf: Pt; close: Pt; nn: Pt; sweep: 0 | 1 } {
  const s0 = o.t - o.w / 2, p0 = at(g, s0), p1 = at(g, s0 + o.w);
  const sw = o.swing;
  const nn: Pt = sw ? [g.n[0] * sw.side, g.n[1] * sw.side] : swingN(g, o.t, cen);
  const atEnd = sw?.hinge === "b";
  const hinge = atEnd ? p1 : p0, close = atEnd ? p0 : p1;
  const d: Pt = atEnd ? [-g.u[0], -g.u[1]] : g.u;
  return { hinge, leaf: [hinge[0] + nn[0] * o.w, hinge[1] + nn[1] * o.w], close, nn, sweep: nn[0] * d[1] - nn[1] * d[0] > 0 ? 1 : 0 };
}

/** Где стена — словами, для полосы выбранного проёма. */
export function wallWord(g: Geo, cen: Pt): string {
  if (!g.exterior) return "на перегородке";
  const m = at(g, g.L / 2);
  if (Math.abs(g.u[0]) > Math.abs(g.u[1])) return m[1] < cen[1] ? "на стене сверху" : "на стене снизу";
  return m[0] < cen[0] ? "на стене слева" : "на стене справа";
}

/** Площадь как в 3D (Planwalk: Intl, не больше одной цифры после запятой — 14,95 → «15», не «14,9» от toFixed), «м²». */
const AREA_FMT = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 });
export const areaText = (m2: number): string => `${AREA_FMT.format(m2)} м²`;

function inside(p: Pt, poly: Pt[]): boolean {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i]!, [xj, yj] = poly[j]!;
    if ((yi > p[1]) !== (yj > p[1]) && p[0] < ((xj - xi) * (p[1] - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
}
const rectDist = (p: Pt, bx: [number, number, number, number]): number =>
  Math.hypot(Math.max(bx[0] - p[0], 0, p[0] - bx[2]), Math.max(bx[1] - p[1], 0, p[1] - bx[3]));

/** Расстояние от оси стены (отрезка) до рамки текста; пересекает — 0 (отсечение Лианга — Барски). */
function wallDist(g: Geo, bx: [number, number, number, number]): number {
  const dx = g.b[0] - g.a[0], dy = g.b[1] - g.a[1];
  let t0 = 0, t1 = 1, cut = true;
  for (const [p, q] of [[-dx, g.a[0] - bx[0]], [dx, bx[2] - g.a[0]], [-dy, g.a[1] - bx[1]], [dy, bx[3] - g.a[1]]] as const) {
    if (p === 0) { if (q < 0) { cut = false; break; } continue; }
    const r = q / p;
    if (p < 0) t0 = Math.max(t0, r); else t1 = Math.min(t1, r);
    if (t0 > t1) { cut = false; break; }
  }
  if (cut) return 0;
  const corners: Pt[] = [[bx[0], bx[1]], [bx[2], bx[1]], [bx[0], bx[3]], [bx[2], bx[3]]];
  return Math.min(rectDist(g.a, bx), rectDist(g.b, bx), ...corners.map((c) => near(c, g).d));
}

export type Label = { p: Pt; fn: number; fa: number; two: boolean };
/** Подпись комнаты (имя + площадь) — общее правило, не под лист: рамка текста целиком внутри комнаты с зазором от стен и не на дуге двери
 *  (круг у петли радиусом в ширину двери); не влезает — шрифт меньше (до 0,6), потом только имя. Перебор сетки точек комнаты. */
export function labelAt(poly: Pt[], name: string, area: string | null, arcs: { c: Pt; r: number }[], fs: { n: number; a: number }, walls: Geo[] = []): Label {
  const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const GAP = 10;
  // не влезло нигде (крошечная комната) — только имя мельче всего: точка не на теле стены, а среди таких — дальше от дуги двери (не в центр на дугу)
  let loose: { p: Pt; sc: number } | null = null;
  for (const [k, withArea] of [[1, true], [0.85, true], [0.72, true], [0.6, true], [0.6, false]] as const) {
    const two = withArea && !!area;
    const fn = fs.n * k, fa = fs.a * k;
    const hw = Math.max(name.length * fn * 0.35, two ? area!.length * fa * 0.31 : 0);
    const top = fn * 0.95, bot = two ? fa * 1.25 : fn * 0.3;
    let best: { p: Pt; sc: number } | null = null;
    for (let i = 1; i < 16; i++) for (let j = 1; j < 16; j++) {
      const p: Pt = [x0 + ((x1 - x0) * i) / 16, y0 + ((y1 - y0) * j) / 16];
      if (!inside(p, poly)) continue;
      const bx: [number, number, number, number] = [p[0] - hw - GAP, p[1] - top - GAP, p[0] + hw + GAP, p[1] + bot + GAP];
      const door = arcs.length ? Math.min(...arcs.map((d) => rectDist(d.c, bx) - d.r)) : 999;
      const wall = walls.length ? Math.min(...walls.map((g) => wallDist(g, bx) - g.t / 2)) : 999;   // контур — по осям: текст не на теле стены
      if (!two && k === 0.6) {
        const sc = wall >= 0 ? 1000 + Math.min(door, 80) : wall;            // сперва не на теле стены (толстая), потом дальше от дуги (тонкая)
        if (!loose || sc > loose.sc) loose = { p, sc };
      }
      if (![[bx[0], bx[1]], [bx[2], bx[1]], [bx[0], bx[3]], [bx[2], bx[3]]].every((c) => inside(c as Pt, poly))) continue;
      if (door < 0 || wall < 0) continue;
      const sc = Math.min(door, 80) - Math.hypot(p[0] - (x0 + x1) / 2, p[1] - (y0 + y1) / 2) * 0.05;
      if (!best || sc > best.sc) best = { p, sc };
    }
    if (best) return { p: best.p, fn, fa, two };
  }
  return { p: loose?.p ?? [(x0 + x1) / 2, (y0 + y1) / 2], fn: fs.n * 0.6, fa: fs.a * 0.6, two: false };
}

// ── лист рядом в том же масштабе ──

/** Лист разбора в см панели: точка листа = (x0, y0) + см × pxPerCm → картинка листа целиком ложится в рамку `{x, y, w, h}` см. */
export function sheetRect(sheet: NonNullable<TrialOwnerPanel["sheet"]>, size: { w: number; h: number }): Box {
  return { x: -sheet.x0 / sheet.pxPerCm, y: -sheet.y0 / sheet.pxPerCm, w: size.w / sheet.pxPerCm, h: size.h / sheet.pxPerCm };
}
/** Отданная картинка — тот же лист (пропорции те же с точностью 2 %; превью PDF и повёрнутый лист — нет: масштаб тогда примерный). */
export const sameSheet = (nat: { w: number; h: number }, size: { w: number; h: number }): boolean =>
  nat.w > 0 && nat.h > 0 && Math.abs(nat.w / nat.h - size.w / size.h) / (size.w / size.h) < 0.02;
