// Геометрия комнаты с косыми стенами (А2, план try-kosye-steny-3d-01): рамки стен по рёбрам контура `room.poly`. Без three.js —
// её же читают тесты и ходьба. Единицы — см, оси плана: x → сцена X, y → сцена Z.
//
// ПРАВИЛО ОДНО ДЛЯ ВСЕХ РЁБЕР (прямых и косых): стена — односторонняя плоскость, вдвинутая внутрь комнаты на `inset` (как у коробки,
// `rooms.ts:frameOf`). Концы стены — в точках пересечения вдвинутых линий соседних рёбер (угол «сшит» без щели в любом угле: тупом,
// остром, вогнутом), поэтому в углу нет клина неба, а проёмы, заданные от начала РЕБРА (`offsetCm`), сдвигаются на `shiftCm`.

export type Pt = [number, number];

export interface EdgeFrame {
  /** Номер ребра: от `poly[edge]` к `poly[edge+1]`. */
  edge: number;
  /** Начало стены (u=0) в координатах квартиры, см — вдвинутое на `inset` внутрь. */
  ox: number;
  oy: number;
  /** Единичное направление роста u. */
  dx: number;
  dy: number;
  /** Поворот плоскости вокруг Y: лицо смотрит внутрь (как у коробки: юг 0, восток −π/2, север π, запад π/2). */
  rotY: number;
  /** Длина стены между сшитыми углами, см. */
  lengthCm: number;
  /** На сколько начало стены раньше начала ребра вдоль u, см: `u_стены = offsetCm_ребра + shiftCm`. */
  shiftCm: number;
  /** Длина самого ребра контура, см (проёмы заданы вдоль неё). */
  edgeLengthCm: number;
}

/** Площадь со знаком (>0 — против часовой при x вправо, y вверх). */
export const signedArea = (poly: readonly Pt[]): number =>
  poly.reduce((s, p, i) => { const q = poly[(i + 1) % poly.length]!; return s + p[0] * q[1] - q[0] * p[1]; }, 0) / 2;

/** Точка пересечения двух прямых (точка + направление); параллельны — null. */
function meet(a: Pt, da: Pt, b: Pt, db: Pt): Pt | null {
  const det = da[0] * db[1] - da[1] * db[0];
  if (Math.abs(det) < 1e-9) return null;
  const t = ((b[0] - a[0]) * db[1] - (b[1] - a[1]) * db[0]) / det;
  return [a[0] + da[0] * t, a[1] + da[1] * t];
}

/**
 * Рамки стен по рёбрам контура (против часовой, внутрь — слева от хода). Вырожденное ребро (длина < 1 мм) пропускается номером,
 * `null` в его месте. Угол острее ~10° (вдвинутая линия уезжает далеко) — без сшивки, просто сдвиг вершины по нормали.
 */
export function edgeFrames(poly: readonly Pt[], inset: number): (EdgeFrame | null)[] {
  const n = poly.length;
  const dir: (Pt | null)[] = poly.map((p, i) => {
    const q = poly[(i + 1) % n]!;
    const len = Math.hypot(q[0] - p[0], q[1] - p[1]);
    return len < 0.1 ? null : [(q[0] - p[0]) / len, (q[1] - p[1]) / len];
  });
  /** Вдвинутая линия ребра i: точка и направление. */
  const line = (i: number): [Pt, Pt] | null => {
    const d = dir[i];
    if (!d) return null;
    const p = poly[i]!;
    return [[p[0] - d[1] * inset, p[1] + d[0] * inset], d];   // нормаль внутрь — слева от хода: (−dy, dx)
  };
  /** Начало стены ребра i = вершина i, вдвинутая по обоим соседним рёбрам. */
  const corner = (i: number): Pt => {
    const prev = (i + n - 1) % n;
    const a = line(prev), b = line(i);
    const p = poly[i]!;
    const plain = (d: Pt | null): Pt => d ? [p[0] - d[1] * inset, p[1] + d[0] * inset] : [p[0], p[1]];
    if (!a || !b) return plain(dir[i] ?? dir[prev] ?? null);
    const m = meet(a[0], a[1], b[0], b[1]);
    // острый угол: пересечение уехало далеко от вершины — простой сдвиг по нормали ребра
    if (!m || Math.hypot(m[0] - p[0], m[1] - p[1]) > Math.abs(inset) * 6) return plain(dir[i]!);
    return m;
  };
  return poly.map((p, i) => {
    const d = dir[i];
    if (!d) return null;
    const q = poly[(i + 1) % n]!;
    const s = corner(i), e = corner((i + 1) % n);
    const shift = (p[0] - s[0]) * d[0] + (p[1] - s[1]) * d[1];
    return {
      edge: i,
      ox: s[0], oy: s[1], dx: d[0], dy: d[1],
      rotY: Math.atan2(-d[1], d[0]),
      lengthCm: (e[0] - s[0]) * d[0] + (e[1] - s[1]) * d[1],
      shiftCm: shift,
      edgeLengthCm: Math.hypot(q[0] - p[0], q[1] - p[1]),
    };
  });
}

/** Точка внутри контура (чётность пересечений луча), граница — внутри. */
export function insidePoly(poly: readonly Pt[], x: number, y: number): boolean {
  let inside = false;
  for (let i = 0, j = poly.length - 1; i < poly.length; j = i++) {
    const a = poly[i]!, b = poly[j]!;
    // на ребре — внутри
    const cross = (b[0] - a[0]) * (y - a[1]) - (b[1] - a[1]) * (x - a[0]);
    if (Math.abs(cross) < 1e-6 && x >= Math.min(a[0], b[0]) - 1e-6 && x <= Math.max(a[0], b[0]) + 1e-6 && y >= Math.min(a[1], b[1]) - 1e-6 && y <= Math.max(a[1], b[1]) + 1e-6) return true;
    if ((a[1] > y) !== (b[1] > y) && x < ((b[0] - a[0]) * (y - a[1])) / (b[1] - a[1]) + a[0]) inside = !inside;
  }
  return inside;
}

/**
 * Куски стены `[от, до]` (вдоль неё, см от начала рамки), за которыми — на глубине `depths` наружу от линии стены — лежит САМА комната:
 * плоскость вида за окном и её кайма (тянется на метры вдоль стены) туда не должны заходить. В прямой коробке «за стеной» всегда
 * улица; у контура с вогнутой вершиной продолжение окна уходит внутрь комнаты и встаёт панорамой посреди неё (живой тур Воронежа
 * zcxFcAAe, спальня, 30.11). Тот же смысл, что у `rooms.ts:blockedAlong` (отрезки, занятые другой коробкой).
 */
export function viewBlockedSpans(poly: readonly Pt[], fr: Pick<EdgeFrame, "ox" | "oy" | "dx" | "dy">, depths: readonly number[], uLo: number, uHi: number, step = 1,
  others: readonly (readonly Pt[])[] = []): [number, number][] {
  const out: [number, number][] = [];
  let open: number | null = null;
  for (let u = uLo; u <= uHi + 1e-9; u += step) {
    const hit = depths.some((t) => {
      const x = fr.ox + fr.dx * u + fr.dy * t, y = fr.oy + fr.dy * u - fr.dx * t;
      return insidePoly(poly, x, y) || others.some((o) => insidePoly(o, x, y));
    });
    if (hit && open === null) open = u;
    if (!hit && open !== null) { out.push([open, u - step]); open = null; }
  }
  if (open !== null) out.push([open, uHi]);
  return out;
}

/** Охват контура: [x0, y0, x1, y1]. */
export const polyBounds = (poly: readonly Pt[]): [number, number, number, number] =>
  [Math.min(...poly.map((p) => p[0])), Math.min(...poly.map((p) => p[1])), Math.max(...poly.map((p) => p[0])), Math.max(...poly.map((p) => p[1]))];
