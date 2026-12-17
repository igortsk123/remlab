// Правка окон и дверей владельцем на странице итога Э4 — чистая логика (план try-skvoznoy-02, срез С4; T-try-S4; макет
// remlab-logs/try-s4-maket, правка тура `tools/scout/flat215-demo/index.html` `tro*`). Всё в см листа результата (`trial.panels`).
// Проём живёт на стене плана (ось a→b): `t` — центр вдоль стены, `w` — ширина. Стена проёма — ближайшая к его центру, как её выберет
// воркер, кладя правку в план для 3D (`tools/floorplan/plan_edits.py:_place`: своя стена, ≤ 60 см; окно — только на наружной).
// Проверяет `tests/unit/trial-plan-edit.test.ts`.

import { TRIAL_OPENING_CM_MAX, TRIAL_OPENING_CM_MIN, TRIAL_OPENING_OPS_MAX, type TrialOwnerPanel } from "@/contracts/trial";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import { checkContour, contourLimits, EDGE_MIN_CM, polyAreaCm2, type ContourLimits } from "@/lib/trial/room-contour";
import { vnutrSide, type SideRoom } from "@/lib/trial/door-side";

export type Pt = [number, number];
export type Wall = TrialOwnerPanel["walls"][number];
export type Kind = "door" | "window" | "opening";
export type Geo = { a: Pt; b: Pt; u: Pt; n: Pt; L: number; t: number; exterior: boolean };
/** Проём на странице: `orig` — как в сборке (null — свой новый). */
export type Op = { key: string; kind: Kind; wall: number; t: number; w: number; orig: { wall: number; t: number; w: number } | null; removed: boolean; swing?: DoorSwing; leaves?: 2 };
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
    return [{ key: o.key, kind: o.kind, wall: hit.wall, t: hit.s, w: o.widthCm, orig: { wall: hit.wall, t: hit.s, w: o.widthCm }, removed: false, ...(swing ? { swing } : {}), ...(o.leaves === 2 ? { leaves: 2 as const } : {}) }];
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

/** Открывание двери на плане — ОДНО правило стороны (T-20261202-1, ц4; дугу не рисуем, вид — `doorLeaves`): с листа или по правилу из итога (`o.swing`: сторона и петля относительно стены), нет поля — запасное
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

/** Угол полотна к закрытому положению на 2D-плане (T-20261208-13) и порог двустворчатой: СТРОГО шире — два полотна
 *  (= `rules/trial-room.json:double_door_min_cm` и `index.html:TR_DOOR_MAX`, тест сверяет). */
export const DOOR_LEAF_DEG: number = PLAN_EDITOR.door_leaf_deg;
/** Дверь без стороны открывания (`rules/plan-editor.json:bez_otkryvaniya`): `vnutr` — полотно внутрь комнаты (`door-side.ts`, T-20261208-16/3),
 *  `proyom` — без полотна, `po_pravilu` — запасное правило `swingN`. */
export type DoorNoSwing = "vnutr" | "proyom" | "po_pravilu";
export const DOOR_NO_SWING: DoorNoSwing = PLAN_EDITOR.bez_otkryvaniya === "po_pravilu" ? "po_pravilu" : PLAN_EDITOR.bez_otkryvaniya === "proyom" ? "proyom" : "vnutr";
export const DOUBLE_DOOR_CM = 120;

/** Вид распашной двери в 2D: отрезки полотна [петля, конец] под `deg` к закрытому положению в сторону открывания, без дуги. Длина — ширина проёма;
 *  у двустворчатой (`leaves: 2` или шире порога) — два полотна по половине ширины от обоих концов. Проём не меняется. */
export function doorLeaves(g: Geo, o: { t: number; w: number; swing?: DoorSwing; leaves?: 2; orig?: unknown }, cen: Pt, deg = DOOR_LEAF_DEG, noSwing: DoorNoSwing = DOOR_NO_SWING, rooms: SideRoom[] = []): [Pt, Pt][] {
  if (!o.swing && o.orig !== null && noSwing === "proyom") return [];   // стороны нет — просто проём; `orig: null` — дверь добавил человек
  const side = !o.swing && noSwing === "vnutr" ? vnutrSide(at(g, o.t), g.n, rooms) : null;   // комнат рядом нет — запасное `swingN`
  const { hinge, close, nn } = doorArc(g, side ? { ...o, swing: { side } } : o, cen);
  const two = o.leaves === 2 || o.w > DOUBLE_DOOR_CM, len = two ? o.w / 2 : o.w;
  const c = Math.cos((deg * Math.PI) / 180), s = Math.sin((deg * Math.PI) / 180);
  const leaf = (h: Pt, f: Pt): [Pt, Pt] => {
    const L = Math.hypot(f[0] - h[0], f[1] - h[1]) || 1, d: Pt = [(f[0] - h[0]) / L, (f[1] - h[1]) / L];
    return [h, [h[0] + (d[0] * c + nn[0] * s) * len, h[1] + (d[1] * c + nn[1] * s) * len]];
  };
  return two ? [leaf(hinge, close), leaf(close, hinge)] : [leaf(hinge, close)];
}

/** Где стена — словами, для полосы выбранного проёма. */
export function wallWord(g: Geo, cen: Pt): string {
  if (!g.exterior) return "на перегородке";
  const m = at(g, g.L / 2);
  if (Math.abs(g.u[0]) > Math.abs(g.u[1])) return m[1] < cen[1] ? "на стене сверху" : "на стене снизу";
  return m[0] < cen[0] ? "на стене слева" : "на стене справа";
}

/** Площадь не округляем (владелец TG 4196): как на листе — до сотых (5,93 → «5,93 м²»), без лишних нулей. Одно число в 2D и 3D: тот же формат в
 *  `public/vendor/planwalk/planwalk.html` (функция площади), сверяет `tests/unit/trial-plan-edit.test.ts`. Число — с листа (или слова человека). */
const AREA_FMT = new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 2 });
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

export type Rect = [number, number, number, number];
export type LabelLine = { s: string; area: boolean; size: number; dy: number };
/** Подпись комнаты: `p` — середина блока, строки — со смещением базовой линии `dy` от неё; `rot` — блок повёрнут на −90° (узкое помещение); `halo` — чисто не
 *  влезло, текст с обводкой цветом фона (читается и на стене); `box` — занятое место, чтобы соседние подписи на него не наезжали. */
export type Label = { p: Pt; lines: LabelLine[]; rot: boolean; halo: boolean; box: Rect };

/** Ширина знака в кеглях — замер в браузере на странице (жирное имя 0,55–0,62; площадь 0,45–0,51), строка и запас от стен/соседа (см). */
const CHAR = { name: 0.62, area: 0.52 };
const LEAD = 1.08, ASC = 0.76, GAP = 6;
const GRID = 32;

type Block = { lines: LabelLine[]; w: number; h: number };
/** Строки подписи: имя (при `wrap` — по словам и после дефиса), ниже площадь одной строкой. */
function block(name: string, area: string | null, fn: number, fa: number, wrap: boolean): Block {
  const parts = !name ? [] : wrap ? name.split(/(?<=-)|\s+/).filter(Boolean) : [name];
  const raw = [...parts.map((s) => ({ s, area: false, size: fn })), ...(area ? [{ s: area, area: true, size: fa }] : [])];
  const h = raw.reduce((sum, l) => sum + l.size * LEAD, 0);
  let y = -h / 2;
  const lines = raw.map((l) => {
    const dy = y + l.size * ((LEAD - 1) / 2 + ASC);
    y += l.size * LEAD;
    return { ...l, dy };
  });
  return { lines, h, w: Math.max(0, ...raw.map((l) => l.s.length * l.size * (l.area ? CHAR.area : CHAR.name))) };
}

const rectAt = (p: Pt, w: number, h: number): Rect => [p[0] - w / 2, p[1] - h / 2, p[0] + w / 2, p[1] + h / 2];
/** Зазор между рамками (отрицательный — налезают). */
export const rectGap = (a: Rect, b: Rect): number => Math.max(b[0] - a[2], a[0] - b[2], b[1] - a[3], a[1] - b[3]);

/** Центр масс многоугольника (по площади). */
function centroid(poly: Pt[]): Pt {
  let a = 0, x = 0, y = 0;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i]!, [xj, yj] = poly[j]!, c = xj * yi - xi * yj;
    a += c; x += (xi + xj) * c; y += (yi + yj) * c;
  }
  return a ? [x / (3 * a), y / (3 * a)] : poly[0]!;
}
const polyArea = (poly: Pt[]): number =>
  Math.abs(poly.reduce((s, p, i) => { const q = poly[(i + 1) % poly.length]!; return s + p[0] * q[1] - q[0] * p[1]; }, 0)) / 2;

type Cand = { p: Pt; clear: number; off: number };
/** Препятствия комнаты (грани контура и тела стен рядом) и точки-кандидаты внутри неё: `clear` — запас точки до препятствий, `off` — до центра масс. */
function roomField(poly: Pt[], walls: Geo[]): { obst: Geo[]; pts: Cand[] } {
  const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const edges = poly.map((a, i) => geo({ a, b: poly[(i + 1) % poly.length]!, t: 0, exterior: false }));
  const around = walls.filter((g) => Math.min(g.a[0], g.b[0]) - g.t <= x1 && Math.max(g.a[0], g.b[0]) + g.t >= x0
    && Math.min(g.a[1], g.b[1]) - g.t <= y1 && Math.max(g.a[1], g.b[1]) + g.t >= y0);
  const obst = [...edges, ...around];
  const mid = centroid(poly);
  const raw: Pt[] = [mid, [(x0 + x1) / 2, (y0 + y1) / 2]];
  for (let i = 1; i < GRID; i++) for (let j = 1; j < GRID; j++) raw.push([x0 + ((x1 - x0) * i) / GRID, y0 + ((y1 - y0) * j) / GRID]);
  const pts = raw.filter((p) => inside(p, poly)).map((p) => ({
    p, clear: Math.min(...obst.map((g) => near(p, g).d - g.t / 2)), off: Math.hypot(p[0] - mid[0], p[1] - mid[1]),
  }));
  return { obst, pts };
}

type Arc = { c: Pt; r: number };
/** Лучшее место блока: рамка целиком внутри комнаты с зазором от стен, не на соседних подписях (и не на дуге двери при `arcs`). Лучшее — с наибольшим
 *  запасом от стен для САМОЙ рамки (полюс недоступности для надписи: у Г-образной комнаты — в широкой части, а не в центре масс снаружи), при равном — ближе к середине. */
function fit(f: { obst: Geo[]; pts: Cand[] }, w: number, h: number, arcs: Arc[], taken: Rect[]): Pt | null {
  const need = Math.min(w, h) / 2 + GAP;
  let best: { p: Pt; sc: number } | null = null;
  for (const c of f.pts) {
    if (c.clear < need) continue;
    const bx = rectAt(c.p, w, h);
    if (taken.some((t) => rectGap(bx, t) < GAP) || arcs.some((d) => rectDist(d.c, bx) < d.r)) continue;
    let m = Infinity;
    for (const g of f.obst) {
      m = Math.min(m, wallDist(g, bx) - g.t / 2);
      if (m < GAP) break;
    }
    if (m < GAP) continue;
    const sc = m - c.off * 0.1;
    if (!best || sc > best.sc) best = { p: c.p, sc };
  }
  return best?.p ?? null;
}

/** Чисто не влезло: точка, где рамка задевает меньше всего стен (потом — дальше от них), но на чужие подписи не заходит. */
function squeeze(f: { obst: Geo[]; pts: Cand[] }, w: number, h: number, taken: Rect[]): { p: Pt; sc: number } | null {
  let best: { p: Pt; sc: number } | null = null;
  for (const c of f.pts) {
    const bx = rectAt(c.p, w, h);
    if (taken.some((t) => rectGap(bx, t) < 0)) continue;
    const hits = f.obst.filter((g) => wallDist(g, bx) - g.t / 2 < 0).length;
    const sc = c.clear - hits * 1000 - c.off * 0.05;
    if (!best || sc > best.sc) best = { p: c.p, sc };
  }
  return best;
}

/** Подпись комнаты (имя + площадь) — общее правило, не под лист (владелец TG 4025, 4036): по центру помещения, не на стенах, дуге двери и соседних подписях;
 *  узкое — шрифт меньше (до 0,6), потом имя по словам, потом боком; площадь с листа не выбрасывается никогда — не влезло чисто, ставим с обводкой,
 *  а имя уступаем, только если иначе подписи налезли бы друг на друга. Нечего писать — null. */
export function labelAt(poly: Pt[], name: string, area: string | null, arcs: Arc[], fs: { n: number; a: number }, walls: Geo[] = [], taken: Rect[] = []): Label | null {
  if (!name && !area) return null;
  const f = roomField(poly, walls);
  const done = (p: Pt, b: Block, rot: boolean, halo: boolean): Label => ({ p, lines: b.lines, rot, halo, box: rectAt(p, rot ? b.h : b.w, rot ? b.w : b.h) });
  const words = name.split(/(?<=-)|\s+/).filter(Boolean).length;
  const ladder: [number, boolean, boolean][] = [[1, false, false], [0.85, false, false], [0.72, false, false], [0.6, false, false],
    [0.85, true, false], [0.72, true, false], [0.6, true, false], [0.85, false, true], [0.72, false, true], [0.6, false, true], [0.72, true, true], [0.6, true, true]];
  for (const avoid of arcs.length ? [arcs, []] : [arcs]) {
    for (const [k, wrap, rot] of ladder) {
      if (wrap && words < 2) continue;
      const b = block(name, area, fs.n * k, fs.a * k, wrap);
      const p = fit(f, rot ? b.h : b.w, rot ? b.w : b.h, avoid, taken);
      if (p) return done(p, b, rot, false);
    }
  }
  const small = (n: string, wrap: boolean) => block(n, area, fs.n * 0.6, fs.a * 0.6, wrap);
  // сначала обе строки (имя и площадь), потом только площадь (или только имя, если площади нет) — но без нахлёста на соседей
  const sets: Block[][] = [[small(name, false), ...(words > 1 ? [small(name, true)] : [])], [area ? small("", false) : small(name, false)]];
  for (const set of sets) {
    let best: { p: Pt; b: Block; rot: boolean; sc: number } | null = null;
    for (const b of set) for (const rot of [false, true]) {
      const hit = squeeze(f, rot ? b.h : b.w, rot ? b.w : b.h, taken);
      if (hit && (!best || hit.sc > best.sc)) best = { p: hit.p, b, rot, sc: hit.sc };
    }
    if (best) return done(best.p, best.b, best.rot, true);
  }
  const last = sets[1]![0]!;
  const pole = f.pts.reduce<Cand | null>((a, c) => (!a || c.clear > a.clear ? c : a), null);
  return done(pole?.p ?? centroid(poly), last, false, true);
}

/** Подписи всех комнат плана разом: от меньшей к большей (у маленькой меньше выбора), каждая следующая обходит уже занятое место. */
export function placeLabels(rooms: { contour: Pt[]; name: string; area: string | null }[], arcs: Arc[], fs: { n: number; a: number }, walls: Geo[]): (Label | null)[] {
  const out: (Label | null)[] = rooms.map(() => null);
  const taken: Rect[] = [];
  for (const i of rooms.map((_, i) => i).sort((a, b) => polyArea(rooms[a]!.contour) - polyArea(rooms[b]!.contour))) {
    const r = rooms[i]!;
    const L = labelAt(r.contour, r.name, r.area, arcs, fs, walls, taken);
    out[i] = L;
    if (L) taken.push(L.box);
  }
  return out;
}

// ── лист рядом в том же масштабе ──

/** Лист разбора в см панели: точка листа = (x0, y0) + см × pxPerCm → картинка листа целиком ложится в рамку `{x, y, w, h}` см. */
export function sheetRect(sheet: NonNullable<TrialOwnerPanel["sheet"]>, size: { w: number; h: number }): Box {
  return { x: -sheet.x0 / sheet.pxPerCm, y: -sheet.y0 / sheet.pxPerCm, w: size.w / sheet.pxPerCm, h: size.h / sheet.pxPerCm };
}
/** Отданная картинка — тот же лист (пропорции те же с точностью 2 %; превью PDF и повёрнутый лист — нет: масштаб тогда примерный). */
export const sameSheet = (nat: { w: number; h: number }, size: { w: number; h: number }): boolean =>
  nat.w > 0 && nat.h > 0 && Math.abs(nat.w / nat.h - size.w / size.h) / (size.w / size.h) < 0.02;

// ── разрез комнаты новой стеной (Z44 К9; db/init/059) ──
// Человек ведёт линию новой стены от стены до стены: комната делится на две. Чистая геометрия, без БД; числа — `plan-editor.json`
// (`split_end_tol_cm`, `split_wall_cm`, `side_min_cm`). Та же логика — на странице (`index.html`, блок TRED PURE, `trSplit`), её сверяет
// тест паритета; воркер (`tools/floorplan/room_edits.py`) линию не пересчитывает: берёт готовые контуры частей из строк правок.

export type SplitError = "split_bad" | "split_small" | "split_on_opening";
export type SplitResult =
  | { ok: true; a: Pt[]; b: Pt[]; line: [Pt, Pt]; areaA: number; areaB: number }
  | { ok: false; error: SplitError };
export type SplitOpts = { openings?: { c: Pt; widthCm: number }[]; lim?: ContourLimits; tol?: number; wall?: number };

const rd1 = (v: number): number => Math.round(v * 10) / 10;
const cr = (o: Pt, a: Pt, b: Pt): number => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]);

/** Расстояние от точки до отрезка и доля вдоль него (0…1). */
function toSeg(p: Pt, a: Pt, b: Pt): { d: number; t: number } {
  const dx = b[0] - a[0], dy = b[1] - a[1], L2 = dx * dx + dy * dy;
  const t = L2 > 0 ? Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / L2)) : 0;
  return { d: Math.hypot(p[0] - a[0] - dx * t, p[1] - a[1] - dy * t), t };
}
/** Отрезки пересекаются или касаются (концом — тоже). */
function segsMeet(a: Pt, b: Pt, c: Pt, d: Pt): boolean {
  const d1 = cr(c, d, a), d2 = cr(c, d, b), d3 = cr(a, b, c), d4 = cr(a, b, d);
  if (((d1 > 0 && d2 < 0) || (d1 < 0 && d2 > 0)) && ((d3 > 0 && d4 < 0) || (d3 < 0 && d4 > 0))) return true;
  return toSeg(a, c, d).d < 1e-6 || toSeg(b, c, d).d < 1e-6 || toSeg(c, a, b).d < 1e-6 || toSeg(d, a, b).d < 1e-6;
}
/** Точка строго внутри многоугольника (луч вправо). */
function inRing(p: Pt, ring: readonly Pt[]): boolean {
  let in_ = false;
  for (let i = 0, j = ring.length - 1; i < ring.length; j = i++) {
    const a = ring[i]!, b = ring[j]!;
    if ((a[1] > p[1]) !== (b[1] > p[1]) && p[0] < ((b[0] - a[0]) * (p[1] - a[1])) / (b[1] - a[1]) + a[0]) in_ = !in_;
  }
  return in_;
}

type Loc = { v: number } | { e: number; pt: Pt };
/** Где точка на контуре: у вершины (≤ `tol`) — вершина, иначе на ребре (≤ `tol`) — её проекция на ребро; нигде — null. */
function locate(p: Pt, ring: readonly Pt[], tol: number): Loc | null {
  let bv = -1, bvd = Infinity;
  ring.forEach((q, i) => { const d = Math.hypot(q[0] - p[0], q[1] - p[1]); if (d < bvd) { bvd = d; bv = i; } });
  if (bvd <= tol) return { v: bv };
  let be = -1, bed = Infinity, bt = 0;
  for (let i = 0; i < ring.length; i++) {
    const { d, t } = toSeg(p, ring[i]!, ring[(i + 1) % ring.length]!);
    if (d < bed) { bed = d; be = i; bt = t; }
  }
  if (be < 0 || bed > tol) return null;
  const a = ring[be]!, b = ring[(be + 1) % ring.length]!;
  return { e: be, pt: [rd1(a[0] + (b[0] - a[0]) * bt), rd1(a[1] + (b[1] - a[1]) * bt)] };
}

/** Разрез контура комнаты линией `line` (концы на стенах контура, ≤ `tol`). Части — по убыванию площади: `a` больше (сохраняет комнату
 *  страницы со всем, что в ней стоит), `b` меньше (станет новой комнатой). Отказы: `split_bad` (конец не на стене, оба на одной стороне,
 *  линия по стене / вне комнаты / задевает другой угол, часть не годится как контур), `split_small` (часть уже `side_min_cm`),
 *  `split_on_opening` (дверь или окно на стене у конца линии: новая стена встала бы поперёк проёма). */
export function splitContour(contour: readonly Pt[], line: readonly [Pt, Pt], o: SplitOpts = {}): SplitResult {
  const tol = o.tol ?? PLAN_EDITOR.split_end_tol_cm, wall = o.wall ?? PLAN_EDITOR.split_wall_cm, lim = o.lim ?? contourLimits();
  const bad = (error: SplitError): SplitResult => ({ ok: false, error });
  const base = contour.map((p): Pt => [p[0], p[1]]);
  if (base.length < 3 || line.some((p) => !Array.isArray(p) || p.length !== 2 || !Number.isFinite(p[0]) || !Number.isFinite(p[1]))) return bad("split_bad");
  const l0 = locate(line[0], base, tol), l1 = locate(line[1], base, tol);
  if (!l0 || !l1) return bad("split_bad");
  if ("e" in l0 && "e" in l1 && l0.e === l1.e) return bad("split_bad");           // оба конца на одной стороне — хорда лежит вдоль стены
  // кольцо с вставленными концами; индексы концов — уже в новом кольце
  const ring: Pt[] = [];
  const idx: number[] = [-1, -1];
  base.forEach((p, i) => {
    ring.push(p);
    [l0, l1].forEach((l, k) => { if ("v" in l && l.v === i) idx[k] = ring.length - 1; });
    [l0, l1].forEach((l, k) => { if ("e" in l && l.e === i) { ring.push(l.pt); idx[k] = ring.length - 1; } });
  });
  const [i1, i2] = idx as [number, number];
  const n = ring.length;
  if (i1 < 0 || i2 < 0 || i1 === i2 || (i1 + 1) % n === i2 || (i2 + 1) % n === i1) return bad("split_bad");
  const p1 = ring[i1]!, p2 = ring[i2]!;
  if (Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) < EDGE_MIN_CM) return bad("split_bad");
  for (let k = 0; k < n; k++) {
    if (k === i1 || k === i2) continue;
    if (toSeg(ring[k]!, p1, p2).d < 0.5) return bad("split_bad");                  // линия идёт через чужой угол
    const next = (k + 1) % n;
    if (next === i1 || next === i2) continue;
    if (segsMeet(p1, p2, ring[k]!, ring[next]!)) return bad("split_bad");          // пересекает другую стену
  }
  for (const i of [i1, i2]) {                                                       // по соседним сторонам конца не идти
    for (const nb of [ring[(i + 1) % n]!, ring[(i + n - 1) % n]!]) {
      const other = i === i1 ? p2 : p1;
      if (Math.abs(cr(ring[i]!, other, nb)) < 1e-6 && (other[0] - ring[i]![0]) * (nb[0] - ring[i]![0]) + (other[1] - ring[i]![1]) * (nb[1] - ring[i]![1]) > 0) return bad("split_bad");
    }
  }
  if (!inRing([(p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2], ring)) return bad("split_bad");
  const lo = Math.min(i1, i2), hi = Math.max(i1, i2);
  const parts: Pt[][] = [ring.slice(lo, hi + 1), [...ring.slice(hi), ...ring.slice(0, lo + 1)]];
  const checked = parts.map((c) => ({ c, chk: checkContour(c, lim) }));
  for (const { chk } of checked) if (!chk.ok) return bad(chk.error === "side_min" ? "split_small" : "split_bad");
  for (const op of o.openings ?? []) {
    const half = op.widthCm / 2 + wall / 2;
    if (Math.hypot(op.c[0] - p1[0], op.c[1] - p1[1]) < half || Math.hypot(op.c[0] - p2[0], op.c[1] - p2[1]) < half) return bad("split_on_opening");
  }
  const areas = checked.map(({ c }) => polyAreaCm2(c));
  const [big, small] = areas[0]! >= areas[1]! ? [0, 1] : [1, 0];
  return { ok: true, a: parts[big]!, b: parts[small]!, line: [p1, p2], areaA: areas[big]!, areaB: areas[small]! };
}
