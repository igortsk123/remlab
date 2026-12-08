// Контуры стен для 2D-плана (T-20261207-30, чистка Ч5 плана etazhi-nejroset-chistki-01; владелец TG 4405): раньше каждая стена рисовалась своим
// штрихом с квадратным торцом, и на изломе (эркер, скошенный угол) торцы торчали зубцами. Теперь стена — многоугольник вдоль своей оси, а в узле
// (концы стен в одной точке) соседние по кругу стены обрезаются по общей точке пересечения их граней — и снаружи угла, и внутри. Стены разной
// толщины в узле — обычное дело (наружная с перегородкой), поэтому не одна ломаная с `linejoin`. Точка дальше предела (очень острый или почти
// прямой стык разной толщины) — торцы остаются прямыми, а снаружи угла добавляется скос. Свободный конец — как раньше (выступ на полтолщины);
// конец, упёртый в середину другой стены, доводится до её оси. Рисунок не меняет план: проёмы и правка — по осям.
// Проверяет `tests/unit/trial-wall-shapes.test.ts`.

import { near, type Geo, type Pt } from "@/lib/trial/plan-edit";

/** Концы ближе этого (см) — один узел; точка стыка граней не дальше `MITER` полутолщин от узла. */
export const JOIN_CM = 2;
const MITER = 3;

/** Конец стены: `d` — от конца вдоль стены, `h` — полутолщина, `l` / `r` — углы торца слева и справа от `d`, `node` — точка узла (нет у свободного). */
type End = { p: Pt; d: Pt; h: number; L: number; l: Pt; r: Pt; node: Pt | null };
const cross = (a: Pt, b: Pt): number => a[0] * b[1] - a[1] * b[0];
const plus = (p: Pt, v: Pt, k: number): Pt => [p[0] + v[0] * k, p[1] + v[1] * k];
const angle = (e: End): number => Math.atan2(e.d[1], e.d[0]);
const end = (p: Pt, d: Pt, h: number, L: number): End => {
  const left: Pt = [-d[1], d[0]];
  return { p, d, h, L, l: plus(p, left, h), r: plus(p, left, -h), node: null };
};

/** Стык стены `i` и следующей по кругу `j`: где левая грань `i` встречает правую грань `j`; null — граням не сойтись рядом с узлом. */
function meet(n: Pt, i: End, j: End): Pt | null {
  const den = cross(i.d, j.d);
  if (Math.abs(den) < 1e-6) return null;
  const a = plus(n, [-i.d[1], i.d[0]], i.h), b = plus(n, [-j.d[1], j.d[0]], -j.h);
  const ab: Pt = [b[0] - a[0], b[1] - a[1]];
  const s = cross(ab, j.d) / den, r = cross(ab, i.d) / den;       // a + s·i.d = b + r·j.d
  const m = plus(a, i.d, s);
  // вглубь стены стык не уходит дальше суммы полутолщин (иначе почти прямой стык разной толщины даёт длинный клин вместо ступеньки) и половины длины
  const deep = s > Math.min(i.h + j.h, i.L / 2) || r > Math.min(i.h + j.h, j.L / 2);
  return deep || Math.hypot(m[0] - n[0], m[1] - n[1]) > MITER * Math.max(i.h, j.h) ? null : m;
}

/** Насколько продлить свободный конец наружу (против `d`): упёрт в другую стену — до её оси, иначе полтолщины, как раньше. */
function freeEnd(gs: Geo[], wall: number, e: End): number {
  const out: Pt = [-e.d[0], -e.d[1]];
  for (let j = 0; j < gs.length; j++) {
    const g = gs[j]!;
    if (j === wall || near(e.p, g).d > g.t / 2 + 0.5) continue;
    const den = cross(out, g.u);
    if (Math.abs(den) < 0.2) continue;                            // почти вдоль той стены — это не упор
    const s = cross([g.a[0] - e.p[0], g.a[1] - e.p[1]], g.u) / den;
    return Math.max(0, Math.min(s, g.t));
  }
  return e.h;
}

/** Стены и скосы — многоугольники одного обхода: рисуются одним `<path>` (nonzero), без швов между соседями и без дыр в наложениях. */
export function wallShapes(gs: Geo[]): Pt[][] {
  const walls = gs.map((g) => [end(g.a, g.u, g.t / 2, g.L), end(g.b, [-g.u[0], -g.u[1]], g.t / 2, g.L)] as const);
  const nodes: { wall: number; e: End }[][] = [];
  walls.forEach((pair, wall) => pair.forEach((e) => {
    const node = nodes.find((n) => Math.hypot(n[0]!.e.p[0] - e.p[0], n[0]!.e.p[1] - e.p[1]) <= JOIN_CM);
    if (node) node.push({ wall, e }); else nodes.push([{ wall, e }]);
  }));
  const out: Pt[][] = [];
  for (const node of nodes) {
    if (node.length === 1) {
      const { wall, e } = node[0]!, k = -freeEnd(gs, wall, e);
      e.l = plus(e.l, e.d, k);
      e.r = plus(e.r, e.d, k);
      continue;
    }
    const n = node[0]!.e.p;
    const round = node.map((x) => x.e).sort((x, y) => angle(x) - angle(y));
    round.forEach((i, k) => {
      const j = round[(k + 1) % round.length]!;
      const m = meet(n, i, j);
      i.node = n;
      if (m) {
        i.l = m;
        j.r = m;
      } else if ((angle(j) - angle(i) + 4 * Math.PI) % (2 * Math.PI) > Math.PI + 1e-6) {
        out.push([n, plus(n, [-i.d[1], i.d[0]], i.h), plus(n, [-j.d[1], j.d[0]], -j.h)]);   // скос снаружи угла
      }
    });
  }
  for (const [a, b] of walls) {
    out.push([a.r, ...(a.node ? [a.node] : []), a.l, b.r, ...(b.node ? [b.node] : []), b.l]);
  }
  return out.map(oneWay);
}

/** Один обход у всех многоугольников: при `nonzero` наложения не дают дыр. */
function oneWay(poly: Pt[]): Pt[] {
  const area = poly.reduce((s, p, i) => s + cross(p, poly[(i + 1) % poly.length]!), 0);
  return area < 0 ? [...poly].reverse() : poly;
}
