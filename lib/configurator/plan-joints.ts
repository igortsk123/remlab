// СТЫКИ КОМНАТ ПО ПЛАНУ (T-20261209-04 п.9, замечания директора по кадру e001): когда комнаты стоят по своим местам плана, а не лесенкой,
// между ними появляются общие стены и дыры. Два общих правила, не под один лист:
//  1. ДВЕРИ: общий проём лист хранит в ОБЕИХ комнатах (у каждой — «своя» дверь с отступом на глаз, они не совпадают на 4–10 см) — две створки
//     висели поперёк стены, а где соседа с дверью нет — створка упиралась в глухую стену. Створка остаётся у одной комнаты (где просторнее —
//     туда и открывается), у второй — проём без створки на том же месте (`reconcilePlanDoors`).
//  2. ДЫРЫ: участок плана, который не вошёл ни в одну комнату (шахта, ниша у коридора, зазор контуров) и закрыт комнатами со всех сторон,
//     показывался дырой в полу — пустотой цвета фона. Такой участок получает свою коробку без дверей (`planFillFromPanels`).
// Оба расчёта — чистые функции без three.js: тесты `tests/unit/plan-joints.test.ts`.

import type { Opening } from "@/contracts/apartment";

export type Pt = [number, number];

/** Комната в том виде, как её собирает мост: ядро `x, y, w, d`, контур `poly` (вершины в координатах квартиры) и проёмы. */
export interface JointRoom {
  id: string;
  x: number;
  y: number;
  w: number;
  d: number;
  poly?: Pt[];
  openings: Opening[];
  polyOpenings?: Opening[];
}

interface Wall {
  a: Pt;
  len: number;
  ux: number;
  uy: number;
  /** Куда записывать проём: сторона ядра (у комнаты без контура) или номер ребра контура. */
  side?: Opening["wall"];
  edge?: number;
}

/** Расстояние между осями соседних стен, до которого комнаты считаются смежными, см (стены тура — по 8–25 см, контуры стыкуются вплотную). */
const ADJ_CM = 30;
/** Доля ширины более узкого проёма, при которой два проёма соседних комнат — один и тот же. */
const SAME_FRAC = 0.3;
/** Уже этого проём не добавляем, см. */
const MIN_OPENING_CM = 30;
const DOOR_TOP_CM = 205;

const isPortal = (o: Opening): boolean => o.kind === "door" || o.kind === "opening" || o.kind === "balcony";
const hasPoly = (r: JointRoom): boolean => !!r.poly && r.poly.length >= 3;

/** Стены комнаты в координатах квартиры: рёбра контура, у прямоугольной — четыре стороны ядра; отсчёт проёма — от `a` к концу стены. */
function wallsOf(r: JointRoom): Wall[] {
  const mk = (a: Pt, b: Pt, extra: Pick<Wall, "side" | "edge">): Wall => {
    const len = Math.hypot(b[0] - a[0], b[1] - a[1]);
    return { a, len, ux: len ? (b[0] - a[0]) / len : 1, uy: len ? (b[1] - a[1]) / len : 0, ...extra };
  };
  if (hasPoly(r)) return r.poly!.map((p, k) => mk(p, r.poly![(k + 1) % r.poly!.length]!, { edge: k }));
  const { x, y, w, d } = r;
  return [
    mk([x, y], [x + w, y], { side: "south" }), mk([x, y + d], [x + w, y + d], { side: "north" }),
    mk([x, y], [x, y + d], { side: "west" }), mk([x + w, y], [x + w, y + d], { side: "east" }),
  ];
}

const openingsOn = (r: JointRoom, w: Wall): { o: Opening; idx: number }[] => {
  const list = w.edge !== undefined ? r.polyOpenings ?? [] : r.openings;
  return list.flatMap((o, idx) => ((w.edge !== undefined ? o.edge === w.edge : o.wall === w.side && o.edge === undefined) ? [{ o, idx }] : []));
};

const copy = (r: JointRoom): JointRoom => ({ ...r, openings: [...r.openings], ...(r.polyOpenings ? { polyOpenings: [...r.polyOpenings] } : {}) });

/**
 * Двери и проёмы по общим стенам комнат плана. Комнаты без соседей по плану не меняются. Возвращает новые комнаты (исходные не трогает).
 */
export function reconcilePlanDoors(input: JointRoom[]): JointRoom[] {
  const rooms = input.map(copy);
  const walls = rooms.map(wallsOf);
  const areaOf = (i: number): number => rooms[i]!.w * rooms[i]!.d;
  // правки собираем и применяем после обхода: индексы проёмов в списках не должны сдвигаться по ходу
  const replace = new Map<string, Opening>();   // «комната|массив|индекс» → проём-замена
  const additions: { room: number; poly: boolean; opening: Opening }[] = [];
  const key = (room: number, poly: boolean, idx: number): string => `${room}|${poly ? "p" : "o"}|${idx}`;

  for (let i = 0; i < rooms.length; i++) {
    for (let j = i + 1; j < rooms.length; j++) {
      for (const wa of walls[i]!) {
        for (const wb of walls[j]!) {
          if (!wa.len || !wb.len) continue;
          // параллельны (допуск ~3°) и лежат на одной линии в пределах толщины стен
          if (Math.abs(wa.ux * wb.uy - wa.uy * wb.ux) > 0.05) continue;
          const dist = (p: Pt): number => Math.abs((p[0] - wa.a[0]) * wa.uy - (p[1] - wa.a[1]) * wa.ux);
          const bEnd: Pt = [wb.a[0] + wb.ux * wb.len, wb.a[1] + wb.uy * wb.len];
          if (dist(wb.a) > ADJ_CM || dist(bEnd) > ADJ_CM) continue;
          const along = (p: Pt): number => (p[0] - wa.a[0]) * wa.ux + (p[1] - wa.a[1]) * wa.uy;
          const lo = Math.max(0, Math.min(along(wb.a), along(bEnd))), hi = Math.min(wa.len, Math.max(along(wb.a), along(bEnd)));
          if (hi - lo < MIN_OPENING_CM) continue;
          const spanA = (o: Opening): [number, number] => [o.offsetCm, o.offsetCm + o.widthCm];
          // проём стены B в отсчёте стены A
          const spanB = (o: Opening): [number, number] => {
            const t0 = along([wb.a[0] + wb.ux * o.offsetCm, wb.a[1] + wb.uy * o.offsetCm]);
            const t1 = along([wb.a[0] + wb.ux * (o.offsetCm + o.widthCm), wb.a[1] + wb.uy * (o.offsetCm + o.widthCm)]);
            return [Math.min(t0, t1), Math.max(t0, t1)];
          };
          const onA = openingsOn(rooms[i]!, wa).filter((x) => isPortal(x.o)), onB = openingsOn(rooms[j]!, wb).filter((x) => isPortal(x.o));
          const overlap = (p: [number, number], q: [number, number]): number => Math.min(p[1], q[1]) - Math.max(p[0], q[0]);
          const usedB = new Set<number>();
          // проём `[s0, s1]` (в отсчёте стены A) → проём без створки в стене `w` (в её отсчёте); null — короче допустимого
          const portalIn = (w: Wall, s0: number, s1: number, h?: number): Opening | null => {
            const at = (u: number): number => (wa.a[0] + wa.ux * u - w.a[0]) * w.ux + (wa.a[1] + wa.uy * u - w.a[1]) * w.uy;
            const t0 = at(s0), t1 = at(s1);
            const off = Math.max(0, Math.min(t0, t1)), end = Math.min(w.len, Math.max(t0, t1));
            if (end - off < MIN_OPENING_CM) return null;
            return { kind: "opening", wall: w.side ?? "north", ...(w.edge !== undefined ? { edge: w.edge } : {}), offsetCm: off, widthCm: end - off,
              heightCm: Math.min(h ?? DOOR_TOP_CM, DOOR_TOP_CM) };
          };
          for (const a of onA) {
            const sa = spanA(a.o);
            const m = onB.find((b) => !usedB.has(b.idx) && overlap(sa, spanB(b.o)) >= SAME_FRAC * Math.min(a.o.widthCm, b.o.widthCm));
            if (m) {
              usedB.add(m.idx);
              // хозяин проёма: входная дверь, затем настоящая дверь перед проёмом без створки, затем комната попросторнее
              const score = (o: Opening, room: number): number => (o.isEntrance ? 1e6 : 0) + (o.kind === "opening" ? 0 : 1e4) + areaOf(room) / 1e4;
              const aOwns = score(a.o, i) >= score(m.o, j);
              const ownSpan = aOwns ? sa : spanB(m.o);
              const other = aOwns ? { room: j, wall: wb, idx: m.idx } : { room: i, wall: wa, idx: a.idx };
              const p = portalIn(other.wall, ownSpan[0], ownSpan[1], (aOwns ? a.o : m.o).heightCm);
              if (p) replace.set(key(other.room, other.wall.edge !== undefined, other.idx), p);
            } else {
              // у соседа на этом месте проёма нет — дверь вела бы в глухую стену: проём в стене соседа
              const cl: [number, number] = [Math.max(lo, sa[0]), Math.min(hi, sa[1])];
              const p = cl[1] - cl[0] >= MIN_OPENING_CM ? portalIn(wb, cl[0], cl[1], a.o.heightCm) : null;
              if (p) additions.push({ room: j, poly: wb.edge !== undefined, opening: p });
            }
          }
          // проёмы стены B, которым нет пары в A, — тем же правилом в стену A
          for (const b of onB) {
            if (usedB.has(b.idx)) continue;
            const sb = spanB(b.o);
            const cl: [number, number] = [Math.max(lo, sb[0]), Math.min(hi, sb[1])];
            const p = cl[1] - cl[0] >= MIN_OPENING_CM ? portalIn(wa, cl[0], cl[1], b.o.heightCm) : null;
            if (p) additions.push({ room: i, poly: wa.edge !== undefined, opening: p });
          }
        }
      }
    }
  }

  rooms.forEach((r, i) => {
    r.openings = r.openings.map((o, idx) => replace.get(key(i, false, idx)) ?? o);
    if (r.polyOpenings) r.polyOpenings = r.polyOpenings.map((o, idx) => replace.get(key(i, true, idx)) ?? o);
  });
  for (const ad of additions) {
    const r = rooms[ad.room]!;
    if (ad.poly) r.polyOpenings = [...(r.polyOpenings ?? []), ad.opening];
    else r.openings = [...r.openings, ad.opening];
  }
  return rooms;
}

/** Комната плана тура: `trial.panels[].rooms[]` — `contour` в сантиметрах плана (y вниз). */
type PanelRoom = { id?: string; contour?: [number, number][] };

/** Заполнение дыры плана: участок внутри квартиры, не вошедший ни в одну комнату. */
export interface PlanFill {
  id: string;
  /** Угол охвата (минимум x, y), см, в координатах плана; `poly` — от этого угла. */
  x: number;
  y: number;
  w: number;
  d: number;
  poly: Pt[];
}

const inPoly = (poly: readonly Pt[], x: number, y: number): boolean => {
  let c = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const [xi, yi] = poly[i]!, [xj, yj] = poly[j]!;
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) c = !c;
  }
  return c;
};

/** Ломаная без лишних вершин: лежащие на одной прямой с соседями (допуск `tol`, см) убираются. */
function simplify(poly: Pt[], tol: number): Pt[] {
  let pts = poly;
  for (let changed = true; changed && pts.length > 3;) {
    changed = false;
    for (let i = 0; i < pts.length; i++) {
      const p = pts[(i + pts.length - 1) % pts.length]!, q = pts[i]!, n = pts[(i + 1) % pts.length]!;
      const l = Math.hypot(n[0] - p[0], n[1] - p[1]) || 1;
      if (Math.abs((q[0] - p[0]) * (n[1] - p[1]) - (q[1] - p[1]) * (n[0] - p[0])) / l <= tol) {
        pts = pts.filter((_, k) => k !== i);
        changed = true;
        break;
      }
    }
  }
  return pts;
}

/** Внешняя граница набора ячеек: обход рёбер ячеек без соседа в наборе; самый длинный из замкнутых обходов. */
function traceOuter(cells: Set<number>, W: number): Pt[] {
  // ребро — от угла к углу сетки (gx, gy — левый верхний угол ячейки)
  const next = new Map<string, Pt[]>();
  const add = (a: Pt, b: Pt): void => { const k = `${a[0]},${a[1]}`; next.set(k, [...(next.get(k) ?? []), b]); };
  for (const c of cells) {
    const gx = c % W, gy = (c / W) | 0;
    if (!cells.has(c - W)) add([gx, gy], [gx + 1, gy]);
    if (!cells.has(c + 1)) add([gx + 1, gy], [gx + 1, gy + 1]);
    if (!cells.has(c + W)) add([gx + 1, gy + 1], [gx, gy + 1]);
    if (!cells.has(c - 1)) add([gx, gy + 1], [gx, gy]);
  }
  const loops: Pt[][] = [];
  while (next.size) {
    const startKey = next.keys().next().value as string;
    const start = startKey.split(",").map(Number) as Pt;
    const loop: Pt[] = [start];
    let cur = start;
    for (let guard = 0; guard < 1_000_000; guard++) {
      const ks = `${cur[0]},${cur[1]}`;
      const outs = next.get(ks);
      if (!outs?.length) break;
      const nxt = outs.shift()!;
      if (!outs.length) next.delete(ks);
      if (nxt[0] === start[0] && nxt[1] === start[1]) break;
      loop.push(nxt);
      cur = nxt;
    }
    loops.push(loop);
  }
  loops.sort((a, b) => b.length - a.length);
  return loops[0] ?? [];
}

/**
 * Дыры плана. Контуры комнат листа стыкуются вплотную, но не покрывают всё: между санузлом, коридором и кухней остаётся ниша, у косой
 * стены — щель. Всё, что внутри квартиры (снаружи не дотянуться), не меньше `minAreaCm2` и `minSideCm` в поперечнике, — дыра.
 * Растр с шагом `cell` см; контур дыры — по границе ячеек, лишние вершины сняты. Нет плана с двумя и более контурами — пусто.
 */
export function planFillFromPanels(
  panels: { rooms?: PanelRoom[] }[] | undefined, openId?: string,
  opts: { cell?: number; minAreaCm2?: number; minSideCm?: number; maxAreaCm2?: number } = {},
): PlanFill[] {
  const cell = opts.cell ?? 4, minArea = opts.minAreaCm2 ?? 2500, minSide = opts.minSideCm ?? 16, maxArea = opts.maxAreaCm2 ?? 150000;
  const ps = (panels ?? []).filter((p) => Array.isArray(p?.rooms));
  const panel = ps.find((p) => p.rooms!.some((r) => r?.id === openId)) ?? ps[0];
  const polys = (panel?.rooms ?? []).flatMap((r) => (Array.isArray(r?.contour) && r.contour.length >= 3
    && r.contour.every((p) => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite)) ? [r.contour] : []));
  if (polys.length < 2) return [];
  const all = polys.flat();
  const x0 = Math.min(...all.map((p) => p[0])) - cell, y0 = Math.min(...all.map((p) => p[1])) - cell;
  const W = Math.ceil((Math.max(...all.map((p) => p[0])) + cell - x0) / cell) + 1, H = Math.ceil((Math.max(...all.map((p) => p[1])) + cell - y0) / cell) + 1;
  if (W * H > 4_000_000) return [];
  const covered = new Uint8Array(W * H);
  for (let gy = 0; gy < H; gy++) {
    for (let gx = 0; gx < W; gx++) {
      const px = x0 + (gx + 0.5) * cell, py = y0 + (gy + 0.5) * cell;
      if (polys.some((p) => inPoly(p, px, py))) covered[gy * W + gx] = 1;
    }
  }
  // «снаружи» — всё, до чего доходит заливка от края растра по непокрытым ячейкам
  const label = new Int32Array(W * H);   // 0 — не просмотрено; -1 — снаружи; >0 — номер дыры
  const flood = (sx: number, sy: number, mark: number): number[] => {
    const stack = [sy * W + sx], cells: number[] = [];
    label[sy * W + sx] = mark;
    while (stack.length) {
      const c = stack.pop()!, cx = c % W, cy = (c / W) | 0;
      cells.push(c);
      for (const [dx, dy] of [[1, 0], [-1, 0], [0, 1], [0, -1]] as const) {
        const nx = cx + dx, ny = cy + dy;
        if (nx < 0 || ny < 0 || nx >= W || ny >= H) continue;
        const n = ny * W + nx;
        if (covered[n] || label[n]) continue;
        label[n] = mark;
        stack.push(n);
      }
    }
    return cells;
  };
  flood(0, 0, -1);
  const out: PlanFill[] = [];
  let mark = 0;
  for (let c = 0; c < W * H; c++) {
    if (covered[c] || label[c]) continue;
    const cells = flood(c % W, (c / W) | 0, ++mark);
    const area = cells.length * cell * cell;
    let minX = W, maxX = 0, minY = H, maxY = 0;
    for (const k of cells) { const cx = k % W, cy = (k / W) | 0; minX = Math.min(minX, cx); maxX = Math.max(maxX, cx); minY = Math.min(minY, cy); maxY = Math.max(maxY, cy); }
    if (area < minArea || area > maxArea || Math.min(maxX - minX + 1, maxY - minY + 1) * cell < minSide) continue;
    const ring = traceOuter(new Set(cells), W).map(([gx, gy]): Pt => [x0 + gx * cell, y0 + gy * cell]);
    const pts = simplify(ring, cell * 0.75).map((p): Pt => [Math.round(p[0] * 10) / 10, Math.round(p[1] * 10) / 10]);
    if (pts.length < 3) continue;
    const bx = Math.min(...pts.map((p) => p[0])), by = Math.min(...pts.map((p) => p[1]));
    const bw = Math.max(...pts.map((p) => p[0])) - bx, bd = Math.max(...pts.map((p) => p[1])) - by;
    out.push({ id: `fill-${out.length + 1}`, x: bx, y: by, w: bw, d: bd, poly: pts.map((p): Pt => [p[0] - bx, p[1] - by]) });
  }
  return out;
}
