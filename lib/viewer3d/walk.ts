// Где человек может стоять. Чистая геометрия (без three.js) — гоняется тестами.
//
// Правило простое: внутри комнаты с отступом от стен ИЛИ в дверном проёме между комнатами.
// Без второго условия пройти из комнаты в комнату нельзя — отступ от стены закрывает дверь.

import { entranceOf, isIsolatedRoom, type Apartment, type Opening, type Room } from "@/contracts/apartment";
import { closedLeaf, walkDoorLeafDeg } from "@/lib/viewer3d/opening-ir";
import { insidePoly, type Pt } from "@/lib/viewer3d/poly-geometry";
import { leafSegments, type StartOpening } from "@/lib/viewer3d/walk-start";
import RULES from "@/tools/scout/rules/progulka-prohody.json";

export interface Passage {
  x0: number;
  x1: number;
  y0: number;
  y1: number;
  /** Проход по проёму косой стены: сами углы (тогда `x0…y1` — только охват). */
  poly?: [number, number][];
  /** Точка прохода обязана лежать ещё и в одной из этих областей (обе комнаты и сам проём в стенах между ними). */
  within?: [number, number][][];
}

export function inPassage(p: Passage, x: number, y: number): boolean {
  return x >= p.x0 && x <= p.x1 && y >= p.y0 && y <= p.y1 && (!p.poly || insidePoly(p.poly, x, y))
    && (!p.within || p.within.some((w) => insidePoly(w, x, y)));
}

/** Проём стены контура в своих осях: начало ребра, орт вдоль, орт НАРУЖУ из комнаты и отрезок `[from, to]` вдоль ребра. */
interface Portal { px: number; py: number; ux: number; uy: number; nx: number; ny: number; from: number; to: number }

/** Проёмы комнаты, через которые можно пройти: двери и проёмы без створки; окна и входная — нет. */
function portalsOf(poly: [number, number][], openings: Room["polyOpenings"]): Portal[] {
  return (openings ?? []).flatMap((o): Portal[] => {
    if (o.kind === "window" || o.isEntrance) return [];
    const i = o.edge ?? -1, p = poly[i], q = poly[(i + 1) % poly.length];
    if (!p || !q) return [];
    const len = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1, ux = (q[0] - p[0]) / len, uy = (q[1] - p[1]) / len;
    const mid = o.offsetCm + o.widthCm / 2;
    const out = insidePoly(poly, p[0] + ux * mid - uy * 3, p[1] + uy * mid + ux * 3) ? -1 : 1;
    return [{ px: p[0], py: p[1], ux, uy, nx: -uy * out, ny: ux * out, from: o.offsetCm, to: o.offsetCm + o.widthCm }];
  });
}

/**
 * ПРОХОДЫ КОМНАТ С КОНТУРОМ (T-20261210-a4-prohody, владелец TG 4505: «входить в помещения и ходить между ними»). У тура по плану
 * стены — это контур `poly`, а двери — `polyOpenings` на его рёбрах; прежние проходы шли по сторонам коробки комнаты (`openings`) и
 * искали соседа в 20 см — у толстой стены или непрямой комнаты проход вставал не там, и из 600 комнат сотни не войти было в 176.
 * Проход — только СКВОЗНОЙ проём (приёмка Codex 10.12): проём есть в стенах ОБЕИХ комнат, стены смотрят друг на друга не дальше
 * `wall_max_cm`, общая ширина не меньше `min_through_cm`, между стенами нет третьей комнаты. Пол прохода — только в этой общей ширине
 * и только внутри двух комнат и самого проёма: соседа без встречного проёма рисуют глухой стеной — прохода туда нет.
 */
export function polyPassages(rooms: Room[]): Passage[] {
  const list = rooms.flatMap((r) => r.poly && r.poly.length >= 3
    ? [{ poly: r.poly as [number, number][], portals: portalsOf(r.poly as [number, number][], r.polyOpenings) }] : []);
  const out: Passage[] = [];
  for (const a of list) {
    for (const e of a.portals) {
      for (const b of list) {
        if (b === a) continue;
        for (const f of b.portals) {
          // стены параллельны (допуск ~3°) и смотрят друг на друга
          if (Math.abs(e.ux * f.uy - e.uy * f.ux) > 0.05 || e.nx * f.nx + e.ny * f.ny > 0) continue;
          // встречный проём в осях этой стены: `along` — вдоль неё, `across` — от неё наружу
          const along = (s: number): number => (f.px + f.ux * s - e.px) * e.ux + (f.py + f.uy * s - e.py) * e.uy;
          const across = (s: number): number => (f.px + f.ux * s - e.px) * e.nx + (f.py + f.uy * s - e.py) * e.ny;
          const t0 = along(f.from), t1 = along(f.to), c0 = across(f.from), c1 = across(f.to);
          const lo = Math.max(e.from, Math.min(t0, t1)), hi = Math.min(e.to, Math.max(t0, t1));
          if (hi - lo < RULES.min_through_cm) continue;
          const gapAt = (u: number): number => c0 + ((u - t0) / (t1 - t0)) * (c1 - c0);
          const u0 = lo + RULES.jamb_cm, u1 = hi - RULES.jamb_cm;
          const g0 = gapAt(u0), g1 = gapAt(u1);
          if (u1 <= u0 || Math.min(g0, g1) < -RULES.overlap_cm || Math.max(g0, g1) > RULES.wall_max_cm) continue;
          const at = (u: number, v: number): [number, number] => [e.px + e.ux * u + e.nx * v, e.py + e.uy * u + e.ny * v];
          const third = (x: number, y: number): boolean => list.some((c) => c !== a && c !== b && insidePoly(c.poly, x, y));
          let blocked = false;
          for (let k = 0; k <= 8 && !blocked; k++) {
            const u = u0 + ((u1 - u0) * k) / 8;
            for (let v = 1; v < gapAt(u) - 1 && !blocked; v += 3) blocked = third(...at(u, v));
          }
          if (blocked) continue;
          const hole = [at(u0, Math.min(0, g0) - 2), at(u1, Math.min(0, g1) - 2), at(u1, Math.max(0, g1) + 2), at(u0, Math.max(0, g0) + 2)];
          const quad = [at(u0, -RULES.depth_cm), at(u1, -RULES.depth_cm), at(u1, g1 + RULES.depth_cm), at(u0, g0 + RULES.depth_cm)];
          const xs = quad.map((c) => c[0]), ys = quad.map((c) => c[1]);
          out.push({ x0: Math.min(...xs), x1: Math.max(...xs), y0: Math.min(...ys), y1: Math.max(...ys), poly: quad, within: [a.poly, b.poly, hole] });
        }
      }
    }
  }
  return out;
}

/**
 * Прямоугольники дверных проёмов (и открытых порталов) в координатах квартиры, см.
 *
 * ТОЛЩИНА ОБЯЗАНА ПЕРЕКРЫВАТЬ ОТСТУП ОТ СТЕН. Иначе между «внутри комнаты с отступом 28 см» и
 * «в проёме ±20 см» остаётся мёртвая полоса 8 см: шаг туда не попадает, и человек упирается в
 * дверь — из гостиной нельзя было выйти в коридор (жалоба владельца 30.09). Берём 90 см: полоса
 * ±45 см с запасом перекрывает отступ 28 см, но не выходит за ширину самого проёма.
 */
export function passages(a: Apartment, thicknessCm = 90, only?: readonly Room[]): Passage[] {
  const out: Passage[] = [];
  // Комната с той стороны проёма должна БЫТЬ. Иначе через входную дверь человек выходит на
  // улицу и гуляет по газону (замер 30.09: ушёл на 40 см за стену дома).
  const roomBeyond = (x: number, y: number): boolean =>
    a.rooms.some((r) => x > r.x && x < r.x + r.w && y > r.y && y < r.y + r.d);
  // `only` — чьи проёмы разбираем (комнаты без контура); «есть ли комната с той стороны» смотрим по всем комнатам квартиры
  for (const r of only ?? a.rooms) {
    for (const o of r.openings) {
      if (o.kind === "window") continue;
      const t = thicknessCm / 2;
      if (o.wall === "south" || o.wall === "north") {
        const x0 = r.x + o.offsetCm;
        const mid = x0 + o.widthCm / 2;
        const y = o.wall === "south" ? r.y : r.y + r.d;
        const outside = o.wall === "south" ? y - 20 : y + 20;
        if (!roomBeyond(mid, outside)) continue;
        out.push({ x0, x1: x0 + o.widthCm, y0: y - t, y1: y + t });
      } else {
        const y0 = r.y + o.offsetCm;
        const mid = y0 + o.widthCm / 2;
        const x = o.wall === "west" ? r.x : r.x + r.w;
        const outside = o.wall === "west" ? x - 20 : x + 20;
        if (!roomBeyond(outside, mid)) continue;
        out.push({ x0: x - t, x1: x + t, y0, y1: y0 + o.widthCm });
      }
    }
  }
  return out;
}

/** Расстояние от точки до отрезка, см. */
function segDist(px: number, py: number, a: [number, number], b: [number, number]): number {
  const vx = b[0] - a[0], vy = b[1] - a[1];
  const len2 = vx * vx + vy * vy;
  const t = len2 === 0 ? 0 : Math.max(0, Math.min(1, ((px - a[0]) * vx + (py - a[1]) * vy) / len2));
  return Math.hypot(px - (a[0] + vx * t), py - (a[1] + vy * t));
}

/** Отступ от стен комнаты с контуром: у крошечной кладовки с полным отступом негде встать — берём половину ширины без 8 см. */
function polyMargin(r: Room, marginCm: number): number {
  return Math.min(marginCm, Math.max(RULES.min_margin_cm, Math.min(r.w, r.d) / 2 - 8));
}

function insideRoom(r: Room, x: number, y: number, marginCm: number): boolean {
  // КОСЫЕ СТЕНЫ (А2): внутри контура и не ближе `marginCm` к любому его ребру (у прямой комнаты — прежний прямоугольник ниже)
  if (r.poly && r.poly.length >= 3) {
    const poly = r.poly as [number, number][];
    const margin = polyMargin(r, marginCm);
    return insidePoly(poly, x, y) && poly.every((p, i) => segDist(x, y, p, poly[(i + 1) % poly.length]!) >= margin);
  }
  return (
    x >= r.x + marginCm && x <= r.x + r.w - marginCm && y >= r.y + marginCm && y <= r.y + r.d - marginCm
  );
}

/** След предмета на полу (см, координаты квартиры): центр, размеры, поворот как у `placeGroup` (ось ширины (cos, −sin)). */
export interface Obstacle {
  x: number;
  y: number;
  w: number;
  d: number;
  rot: number;
  /** Высота, см (demo-15): низкое — столик, пуф — взгляду не мешает; высокое (шкаф, стеллаж) — закрывает предмет за ним. */
  h?: number;
}

export interface WalkArea {
  rooms: Room[];
  passages: Passage[];
  marginCm: number;
  /** Мебель: сквозь неё не ходят (demo-05 п.5 — камера оказывалась внутри абажура торшера). */
  obstacles: Obstacle[];
  /** Полуширина человека: столько держим от края предмета. */
  bodyCm: number;
  /** Открытые створки дверей отрезками на полу (петля — первая точка): тонкая преграда шагу и пути, `leafBarriers`. Нет поля — створок нет. */
  leaves?: [Pt, Pt][];
  /** Все открытые полотна, что рисует 3D (и снятые с преград тоже): старт камеры от них отодвигается, `nearOpenLeaf`. */
  openLeaves?: [Pt, Pt][];
}

/** Полуширина полотна как преграды, см: ближе к створке камера не встаёт (иначе кадр внутри полотна), а сам отрезок насквозь не пересечь. */
export const LEAF_HALF_CM = 6;

/** Шаг `(ax,ay)→(bx,by)` пересекает полотно открытой створки насквозь. Касание не считаем: у самого полотна держит `canStand`. */
export function crossesLeaf(area: WalkArea, ax: number, ay: number, bx: number, by: number): boolean {
  if (!area.leaves?.length) return false;
  const side = (px: number, py: number, qx: number, qy: number, rx: number, ry: number): number => (qx - px) * (ry - py) - (qy - py) * (rx - px);
  return area.leaves.some(([p, q]) => side(ax, ay, bx, by, p[0], p[1]) * side(ax, ay, bx, by, q[0], q[1]) < 0
    && side(p[0], p[1], q[0], q[1], ax, ay) * side(p[0], p[1], q[0], q[1], bx, by) < 0);
}

const nearLeaf = (area: WalkArea, x: number, y: number): boolean =>
  !!area.leaves?.some(([p, q]) => segDist(x, y, p, q) < LEAF_HALF_CM);

/** Контур комнаты: свой, а у комнаты без контура — прямоугольник (юг, восток, север, запад — рёбра 0…3). */
const outlineOf = (r: Room): Pt[] => r.poly && r.poly.length >= 3 ? r.poly as Pt[]
  : [[r.x, r.y], [r.x + r.w, r.y], [r.x + r.w, r.y + r.d], [r.x, r.y + r.d]];

/**
 * Проёмы комнаты в осях её контура (`outlineOf`): у контура — `polyOpenings`; у коробки — `openings` по сторонам, отсчёт у севера и запада
 * зеркален, а петля меняет конец — ровно как `rooms.ts:openingsOnSide`, иначе полотно встало бы не там, где его рисует 3D.
 */
function openingsOf(r: Room): StartOpening[] {
  if (r.poly && r.poly.length >= 3) return r.polyOpenings ?? [];
  const EDGE = { south: 0, east: 1, north: 2, west: 3 } as const;
  return (r.openings ?? []).map((o): StartOpening => {
    const mirror = o.wall === "north" || o.wall === "west";
    const len = o.wall === "north" ? r.w : r.d;
    return { ...o, edge: EDGE[o.wall], offsetCm: mirror ? len - o.offsetCm - o.widthCm : o.offsetCm,
      ...(mirror ? { hinge: o.hinge === "right" ? "left" : "right" } : {}) };
  });
}

/**
 * ОТКРЫТАЯ СТВОРКА — ПРЕГРАДА (T-20261211-stvorka; находка Codex, приёмка ход 58: комната 300×400, дверь на ребре 1, смещение 150, ширина 80,
 * 99° — путь (240,110)→(240,175) шёл сквозь полотно). Угол створки в прогулке — `walkDoorLeafDeg`, петли и сторона — `leafSegments`
 * (те же, откуда их берёт 3D: `Viewer.poseDoorLeaves`, `opening-ir.ts:doorIR`); своего правила здесь нет.
 *
 * НЕ ЗАПИРАЕМ ЧЕЛОВЕКА — ОДНО ПРАВИЛО (приёмка 63, P1: прежний фильтр «конец полотна близко к стене» снимал полотно ещё до проверки пола — комната
 * 300×400, дверь на ребре 1, смещение 50, ширина 80: путь (240,30)→(240,80) шёл сквозь видимое полотно, хотя комната не заперта): здесь
 * преграда — КАЖДОЕ открытое полотно, а снимает его с преград только `relaxLeaves` по одному признаку — полотно единственное, что делит пол
 * на две области (кладовка, санузел, коридор 1 м от этого не закрываются, а стены и мебель держит `canStand`).
 */
function leafSets(a: Apartment): { open: [Pt, Pt][]; barriers: [Pt, Pt][] } {
  const deg = walkDoorLeafDeg();
  const rooms = a.rooms.filter((r) => !r.id.startsWith("fill-"));
  const open: [Pt, Pt][] = [], barriers: [Pt, Pt][] = [];
  for (const r of rooms) {
    const outline = outlineOf(r);
    // полотно, закрытое в 3D (комната без соседей, вход, стена входа), не распахнуто — преграды нет: один признак `closedLeaf`
    const closedOpts = { doorsClosed: isIsolatedRoom(a, r), entranceWall: entranceOf(r).fallbackWall };
    for (const o of openingsOf(r).filter((q) => !closedLeaf(q as Opening, (q as { wall?: string }).wall ?? "", closedOpts))) {
      for (const seg of leafSegments(outline, [o], deg, true)) {
        open.push(seg);   // полотно на экране есть — камера в него не встаёт (`nearOpenLeaf`), даже если `relaxLeaves` снимет его с преград
        barriers.push(seg);
      }
    }
  }
  return { open, barriers };
}

/** Точка ближе `padCm` (6 см полотна + 4 см расхождения контура и коробки в 3D) к какому-либо открытому полотну на экране (преграда оно или нет) — для выбора старта камеры. */
export function nearOpenLeaf(area: WalkArea, x: number, y: number, padCm = LEAF_HALF_CM + 4): boolean {
  return !!area.openLeaves?.some(([p, q]) => segDist(x, y, p, q) < padCm);
}

/**
 * ЗАКЛЮЧИТЕЛЬНЫЙ КОНТРОЛЬ СТАРТА (приёмка 63, P2): выбранная точка старта не ближе `padCm` к открытому полотну на экране. Общий для ВСЕХ путей выбора —
 * основного (`startFrame`), запасных (дверь, мягкие проходы, «самое свободное») и `lastResort` (`walk-start.ts:doorwayFrame` в кладовке без `canStand`;
 * в сохранённом замере e067 other-1 стоял в 3 см от полотна при `stand=true`). Точка у полотна → ближайшая рядом (кольца по 5 см до 80 см), где можно стоять
 * и полотна нет; стоять негде (крошечная комната) — самая далёкая от полотен из стоячих точек комнаты. Стоячих нет вовсе (комната в мебели) или лучше не нашлось — точка как была. `inside` — «эта точка в той же комнате»
 * (вьюер подаёт `walkRoomAt`; без него — любая точка зоны прогулки).
 */
export function clearStartOfLeaves(area: WalkArea, p: { x: number; y: number }, inside?: (x: number, y: number) => boolean, padCm = LEAF_HALF_CM + 4): { x: number; y: number } {
  if (!nearOpenLeaf(area, p.x, p.y, padCm)) return p;
  const here = inside ?? ((x: number, y: number): boolean => inRooms(area, x, y));
  const leafDist = (x: number, y: number): number => Math.min(1e9, ...(area.openLeaves ?? []).map(([a, b]) => segDist(x, y, a, b)));
  const ring = (visit: (x: number, y: number) => boolean): void => {
    for (let r = 5; r <= 80; r += 5) {
      for (let k = 0; k < 24; k += 1) {
        const ang = (k / 24) * Math.PI * 2;
        if (visit(p.x + Math.cos(ang) * r, p.y + Math.sin(ang) * r)) return;
      }
    }
  };
  const found: { p: { x: number; y: number } | null } = { p: null };
  ring((x, y) => {
    if (!here(x, y) || !canStand(area, x, y) || nearOpenLeaf(area, x, y, padCm)) return false;
    found.p = { x, y };
    return true;
  });
  if (found.p) return found.p;
  let best = p, top = leafDist(p.x, p.y);
  ring((x, y) => {
    const d = leafDist(x, y);
    if (d > top && here(x, y) && canStand(area, x, y)) { top = d; best = { x, y }; }   // только стоячие (приёмка 64): камера не встаёт в мебель; таких нет — точка как была
    return false;
  });
  return best;
}

/**
 * Запас от края мебели — 30 см (прогон d8 15.10, приёмка п.5 метрикой «≥ 25 см до ближайшего следа»): при 20 см камера на
 * высоте глаз упиралась взглядом в тумбу и стену за ней — экран целиком серый, не понять, где стоишь. Узкие щели
 * (диван — столик 40 см) от этого не проходятся, как и в жизни с камерой в руках.
 */
export const BODY_CM = 30;

/**
 * ПОДВЕС ВЫШЕ ГОЛОВЫ — НЕ ПРЕПЯТСТВИЕ (T-20261119-115/3, живая проверка 2.19, set7): люстра (низ 244 см, след 60×66 в центре комнаты) считалась
 * мебелью на полу — с запасом «высокое» (+35 см) закрывала середину гостиной, и ни одна точка сетки старта не проходила «≥ 80 см от мебели»
 * (старт падал на запасной с 54 см). Предмет, чей НИЗ выше головы, не мешает ни ходьбе, ни взгляду на уровне глаз. Порог — над головой
 * человека (глаз 162 см, макушка ~175, запас до 190). Правило для всех подвесов: люстра, потолочные и высоко висящие предметы.
 */
export const OVERHEAD_CM = 190;

/** Препятствие ли предмет: не ниже 10 см (не коврик) и его низ не выше головы. `elevCm` — высота низа над полом. */
export function blocksWalk(p: { hCm: number; elevCm?: number }): boolean {
  return p.hCm > 10 && (p.elevCm ?? 0) < OVERHEAD_CM;
}

/**
 * ПОЛ, ПО КОТОРОМУ ХОДЯТ: комнаты и их пристройки (T-20261112-36, владелец TG 1737: «в закуток пройти нельзя»). Пристройка — остаток
 * контура за порталом-стыком (`contracts/apartment.ts:annex`), её коробку с полом рисует `rooms.ts:buildRoom`, а зона прогулки брала
 * только прямоугольники комнат — видимый пол закутка был «стеной». Прямоугольник пристройки — в координатах квартиры, id как у её
 * коробки (`<комната>~<номер>`). Двери пристройки закрыты (ведут в комнаты, которых в сцене нет) — проходов не дают; портал стыка
 * (`opening`) даёт. Балкон (`outdoor`) — не пол комнаты: выход на него — дверь самой комнаты, как прежде.
 */
export function walkRooms(a: Apartment): Room[] {
  return a.rooms.flatMap((r) => [r, ...(r.annexes ?? []).flatMap((p, i): Room[] => {
    if (p.outdoor) return [];
    const sub: Room = { ...r, id: `${r.id}~${i}`, x: r.x + p.x, y: r.y + p.y, w: p.w, d: p.d,
      openings: p.openings.filter((o) => o.kind !== "door" && o.kind !== "balcony") };
    delete sub.annexes;
    return [sub];
  })]);
}

/** Комната квартиры под точкой, пристройка — её комната (`walkRooms`): по ней прогулка сообщает «где я» и догружает обстановку. */
export function walkRoomAt(a: Apartment, x: number, y: number): string | null {
  const r = walkRooms(a).find((q) => q.poly && q.poly.length >= 3 ? insidePoly(q.poly as [number, number][], x, y)
    : x > q.x && x < q.x + q.w && y > q.y && y < q.y + q.d);
  return r ? r.id.split("~")[0]! : null;
}

export function walkArea(a: Apartment, marginCm = 28, obstacles: Obstacle[] = [], bodyCm?: number, opts: { relax?: boolean } = {}): WalkArea {
  // проходы — между комнатами и пристройками (портал стыка): `passages` видит пристройку «комнатой с той стороны»
  const rooms = walkRooms(a);
  const edged = RULES.poly_passages ? rooms.filter((r) => !!r.poly && r.poly.length >= 3) : [];
  const boxed = rooms.filter((r) => !edged.includes(r));
  // `fill-N` — закрытая коробка дыры плана (`plan-joints.ts`), не комната: встать в неё нельзя. Проход она по-прежнему перегораживает
  // (`polyPassages` видит её третьей комнатой между стенами)
  const sets = leafSets(a);
  const area: WalkArea = { openLeaves: sets.open, rooms: rooms.filter((r) => !r.id.startsWith("fill-")), passages: [...polyPassages(edged), ...(boxed.length ? passages({ ...a, rooms }, 90, boxed) : [])], marginCm, obstacles,
    bodyCm: bodyCm ?? (edged.length ? RULES.body_cm : BODY_CM), leaves: sets.barriers };
  // `relax: false` — только для проверок (отрицательный контроль тестов): все открытые полотна — преграды без разбора
  return opts.relax === false ? area : relaxLeaves(area);
}

const RELAX_STEP_CM = 10;
/** Меньше стольких клеток (по 10 см) — не место для старта камеры: закуток за створкой не считаем запертым. */
const RELAX_MIN_CELLS = 10;
const RELAX_MAX_CELLS = 150000;

/**
 * НЕ ЗАПИРАТЬ КАМЕРУ ПОЛОТНОМ (приёмка 306 P1-2: в 4 комнатах из 699 полотно вместе с мебелью отрезало старт от гостиной — e009, e033,
 * e037, e078). Пол с мебелью и полотнами заливается клетками по 10 см; если полотно — единственное, что разделяет две
 * области пола, обе не меньше `RELAX_MIN_CELLS` клеток (закуток, где мог встать старт, и остальная квартира), оно преградой не
 * считается: человек не должен быть заперт, а стена
 * от этого не пропадает (стены и мебель держит `canStand`). Лишь полотна, снятые по этой причине; остальные остаются.
 */
function relaxLeaves(area: WalkArea): WalkArea {
  const all = area.leaves ?? [];
  if (all.length === 0 || area.rooms.length === 0) return area;
  const S = RELAX_STEP_CM;
  const pts = area.rooms.flatMap((r) => (r.poly && r.poly.length >= 3 ? (r.poly as Pt[]) : ([[r.x, r.y], [r.x + r.w, r.y + r.d]] as Pt[])));
  const x0 = Math.min(...pts.map((p) => p[0])), y0 = Math.min(...pts.map((p) => p[1]));
  const nx = Math.ceil((Math.max(...pts.map((p) => p[0])) - x0) / S) + 1, ny = Math.ceil((Math.max(...pts.map((p) => p[1])) - y0) / S) + 1;
  if (nx * ny > RELAX_MAX_CELLS) return area;
  // соседи «через полотно»: у самого полотна по 6 см с каждой стороны стоять нельзя — смежные клетки (10 см) его не разделяют, берём до 2 клеток
  const NB: [number, number][] = [];
  for (let dj = 0; dj <= 2; dj += 1) for (let di = -2; di <= 2; di += 1) if (dj > 0 || di > 0) NB.push([di, dj]);
  let live = all.slice();
  // «можно стоять» без полотен — ОДИН раз (комнаты, проходы, мебель — дорого: 10⁴ клеток × все предметы); на каждом проходе — только срез у живых полотен (nearLeaf, 6 см)
  const noLeaves: WalkArea = { ...area, leaves: [] };
  const base = new Uint8Array(nx * ny);
  for (let j = 0; j < ny; j += 1) for (let i = 0; i < nx; i += 1) base[j * nx + i] = canStand(noLeaves, x0 + i * S, y0 + j * S) ? 1 : 0;
  for (let pass = 0; pass < all.length; pass += 1) {
    const cur: WalkArea = { ...area, leaves: live };
    const ok = base.slice();
    for (const [lp, lq] of live) {
      const iA = Math.max(0, Math.floor((Math.min(lp[0], lq[0]) - LEAF_HALF_CM - x0) / S)), iB = Math.min(nx - 1, Math.ceil((Math.max(lp[0], lq[0]) + LEAF_HALF_CM - x0) / S));
      const jA = Math.max(0, Math.floor((Math.min(lp[1], lq[1]) - LEAF_HALF_CM - y0) / S)), jB = Math.min(ny - 1, Math.ceil((Math.max(lp[1], lq[1]) + LEAF_HALF_CM - y0) / S));
      for (let j = jA; j <= jB; j += 1) for (let i = iA; i <= iB; i += 1) if (ok[j * nx + i] && segDist(x0 + i * S, y0 + j * S, lp, lq) < LEAF_HALF_CM) ok[j * nx + i] = 0;
    }
    const label = new Int32Array(nx * ny).fill(-1), size: number[] = [];
    for (let s = 0; s < nx * ny; s += 1) {
      if (!ok[s] || (label[s] ?? -1) >= 0) continue;
      const id = size.length;
      let n = 0;
      const stack = [s];
      label[s] = id;
      while (stack.length) {
        const c = stack.pop()!, ci = c % nx, cj = (c - ci) / nx;
        n += 1;
        for (let dj = -1; dj <= 1; dj += 1) for (let di = -1; di <= 1; di += 1) {
          const ai = ci + di, aj = cj + dj;
          // только по сторонам клетки: по диагонали «проскакивает» щель в 10 см между мебелью и концом полотна, где человек не пройдёт (e078)
          if ((!di && !dj) || (di && dj) || ai < 0 || aj < 0 || ai >= nx || aj >= ny) continue;
          const b = aj * nx + ai;
          if (!ok[b] || (label[b] ?? -1) >= 0 || crossesLeaf(cur, x0 + ci * S, y0 + cj * S, x0 + ai * S, y0 + aj * S)) continue;
          label[b] = id;
          stack.push(b);
        }
      }
      size.push(n);
    }
    if (size.length < 2) break;
    let drop = -1;
    for (let li = 0; li < live.length && drop < 0; li += 1) {
      const only: WalkArea = { ...area, leaves: [live[li]!] }, rest: WalkArea = { ...area, leaves: live.filter((_, k) => k !== li) };
      // шаг (≤ 2 клетки) пересекает полотно, только если его начало рядом с полотном: перебираем клетки в рамке полотна (+3), а не весь пол
      const [lp, lq] = live[li]!;
      const iLo = Math.max(0, Math.floor((Math.min(lp[0], lq[0]) - x0) / S) - 3), iHi = Math.min(nx - 1, Math.ceil((Math.max(lp[0], lq[0]) - x0) / S) + 3);
      const jLo = Math.max(0, Math.floor((Math.min(lp[1], lq[1]) - y0) / S) - 3), jHi = Math.min(ny - 1, Math.ceil((Math.max(lp[1], lq[1]) - y0) / S) + 3);
      for (let j = jLo; j <= jHi && drop < 0; j += 1) for (let i = iLo; i <= iHi && drop < 0; i += 1) {
        const a = j * nx + i;
        if (!ok[a]) continue;
        for (const [di, dj] of NB) {
          const bi = i + di, bj = j + dj;
          if (bi < 0 || bj < 0 || bi >= nx || bj >= ny) continue;
          const b = bj * nx + bi;
          if (!ok[b] || label[a] === label[b]) continue;
          const ax = x0 + i * S, ay = y0 + j * S, bx = x0 + bi * S, by = y0 + bj * S;
          if (!crossesLeaf(only, ax, ay, bx, by) || crossesLeaf(rest, ax, ay, bx, by)) continue;
          const [la, lb] = [label[a]!, label[b]!];
          if (la !== lb && size[la]! >= RELAX_MIN_CELLS && size[lb]! >= RELAX_MIN_CELLS) { drop = li; break; }
        }
      }
    }
    if (drop < 0) break;
    live = live.filter((_, k) => k !== drop);
  }
  return live.length === all.length ? area : { ...area, leaves: live };
}

function insideObstacle(o: Obstacle, x: number, y: number, pad: number): boolean {
  const r = (o.rot * Math.PI) / 180;
  const dx = x - o.x;
  const dy = y - o.y;
  const u = dx * Math.cos(r) - dy * Math.sin(r); // вдоль ширины
  const v = dx * Math.sin(r) + dy * Math.cos(r); // вдоль глубины
  return Math.abs(u) <= o.w / 2 + pad && Math.abs(v) <= o.d / 2 + pad;
}

/** Расстояние от точки до следа предмета, см (0 — внутри). Тем же поворотом, что `insideObstacle`. */
export function obstacleDistanceCm(o: Obstacle, x: number, y: number): number {
  const r = (o.rot * Math.PI) / 180;
  const dx = x - o.x;
  const dy = y - o.y;
  const u = Math.abs(dx * Math.cos(r) - dy * Math.sin(r)) - o.w / 2;
  const v = Math.abs(dx * Math.sin(r) + dy * Math.cos(r)) - o.d / 2;
  return Math.hypot(Math.max(u, 0), Math.max(v, 0));
}

/** Внутри комнаты или проёма — без учёта мебели. */
export function inRooms(area: WalkArea, x: number, y: number): boolean {
  for (const r of area.rooms) if (insideRoom(r, x, y, area.marginCm)) return true;
  for (const p of area.passages) if (inPassage(p, x, y)) return true;
  return false;
}

export function canStand(area: WalkArea, x: number, y: number): boolean {
  if (area.obstacles?.some((o) => insideObstacle(o, x, y, area.bodyCm ?? BODY_CM))) return false;
  if (nearLeaf(area, x, y)) return false;
  for (const r of area.rooms) if (insideRoom(r, x, y, area.marginCm)) return true;
  for (const p of area.passages) if (inPassage(p, x, y)) return true;
  return false;
}

// Шаг прогулки со скольжением вдоль преграды и путь «иди сюда» в обход мебели — `walk-motion.ts` (T-20261111-14: прежний
// `stepWithSlide` с поворотами шага на 30…120° качался «вбок — назад» у косяков и мебели).

/** Ближайшая точка, где можно стоять — для телепорта в комнату и для тапа мимо пола. */
export function nearestStandable(
  area: WalkArea,
  x: number,
  y: number,
  stepCm = 10,
  maxRings = 12,
): { x: number; y: number } | null {
  if (canStand(area, x, y)) return { x, y };
  for (let ring = 1; ring <= maxRings; ring += 1) {
    const r = ring * stepCm;
    for (let a = 0; a < 16; a += 1) {
      const ang = (a / 16) * Math.PI * 2;
      const px = x + Math.cos(ang) * r;
      const py = y + Math.sin(ang) * r;
      if (canStand(area, px, py)) return { x: px, y: py };
    }
  }
  return null;
}

/** Наведение на предмет: «высокое» закрывает взгляд от 110 см; до следа — от 60 до 180 см по размеру предмета (`frameDistCm`). */
const FRAME_NEAR_CM = 60, FRAME_FAR_CM = 180, FRAME_TALL_CM = 110, FRAME_FILL = 0.45;

/**
 * СКОЛЬКО ДО СЛЕДА ПРЕДМЕТА, ЧТОБЫ ЕГО БЫЛО ВИДНО (demo-20 Б5, владелец 22.10: «после замены ТВ-тумбы и стульев камера должна
 * подойти ближе — сейчас издалека не видно»): больший из размеров (ширина, высота) занимает ~45 % ширины кадра; от центра —
 * минус половина глубины. Стул ≈ 1 м, тумба и диван — 1,8 м.
 */
export function frameDistCm(it: Pick<Obstacle, "w" | "d" | "h">, hfovDeg = 72): number {
  const half = Math.max(it.w, it.h ?? 0) / 2;
  const want = half / Math.tan((hfovDeg * Math.PI) / 360) / FRAME_FILL - it.d / 2;
  return Math.max(FRAME_NEAR_CM, Math.min(FRAME_FAR_CM, want));
}

/**
 * ОТКУДА СМОТРЕТЬ НА ПРЕДМЕТ (demo-15, критика Codex п.5; demo-20 Б5 — дистанция по размеру): `turn` — текущая точка уже на нужном
 * расстоянии (0,7–1,4 от `frameDistCm`) и взгляд не закрыт высоким, только поворот; `move` — ближайшая к текущей точка колец
 * [нужное, +30, +60 см] вокруг следа, где можно стоять, предмет виден и прямой путь проходим; `none` — такой нет, только поворот.
 * Шкаф и стеллаж (высокие и плоские) — только с лица: тесно на нужном расстоянии — ближе (0,75 и 0,55 от него), но не сбоку.
 * `rot` — взгляд позы на предмет: (sin rot, −cos rot); `item` — след предмета (по нему наклон взгляда).
 */
export function frameSpot(area: WalkArea, cur: { x: number; y: number }, at: { x: number; y: number }, hfovDeg = 72): { x: number; y: number; rot: number; kind: "turn" | "move" | "none"; item: Obstacle } {
  const obs = area.obstacles ?? [];
  // след предмета — тот же, что у прогулки (её поворот и размеры), иначе «вокруг» считалось бы не от того контура
  let it: Obstacle = { x: at.x, y: at.y, w: 1, d: 1, rot: 0 }, bd = 15;
  for (const o of obs) { const d = Math.hypot(o.x - at.x, o.y - at.y); if (d < bd) { bd = d; it = o; } }
  const want = frameDistCm(it, hfovDeg);
  const aim = (px: number, py: number) => (Math.atan2(it.x - px, -(it.y - py)) * 180) / Math.PI;
  const seen = (ax: number, ay: number) => {
    const n = Math.max(4, Math.ceil(Math.hypot(it.x - ax, it.y - ay) / 10));
    for (let k = 1; k < n; k++) {
      const px = ax + ((it.x - ax) * k) / n, py = ay + ((it.y - ay) * k) / n;
      if (obstacleDistanceCm(it, px, py) <= 0) return true;                 // дошли до самого предмета
      if (obs.some((o) => o !== it && (o.h ?? 0) >= FRAME_TALL_CM && obstacleDistanceCm(o, px, py) <= 0)) return false;
    }
    return true;
  };
  const path = (bx: number, by: number) => {     // у стены сама точка съёмки может не проходить — первые 40 см пути не проверяем
    const len = Math.hypot(bx - cur.x, by - cur.y), n = Math.max(2, Math.ceil(len / 10));
    for (let k = 1; k <= n; k++) {
      const px = cur.x + ((bx - cur.x) * k) / n, py = cur.y + ((by - cur.y) * k) / n;
      if (Math.hypot(px - cur.x, py - cur.y) >= 40 && !canStand(area, px, py)) return false;
    }
    return true;
  };
  // ВЫСОКОЕ И ПЛОСКОЕ (шкаф, стеллаж) — СМОТРИМ С ЛИЦА, не дальше 60° от его нормали: сбоку в кадр встаёт одна боковина на полкадра
  // (спальня демо 12.12: шкаф до кровати 140 см, нужных 180 см нет — камера только поворачивалась там, где стояла, у торца шкафа)
  const flat = (it.h ?? 0) >= FRAME_TALL_CM && it.w >= it.d * 1.5;
  const face = (px: number, py: number) => {
    if (!flat) return true;
    const r = (it.rot * Math.PI) / 180, dx = px - it.x, dy = py - it.y;
    return dx * Math.sin(r) + dy * Math.cos(r) >= Math.hypot(dx, dy) * 0.5;
  };
  const now = obstacleDistanceCm(it, cur.x, cur.y);
  if (now >= want * 0.7 && now <= want * 1.4 && face(cur.x, cur.y) && seen(cur.x, cur.y)) return { x: cur.x, y: cur.y, rot: aim(cur.x, cur.y), kind: "turn", item: it };
  const nearest = (rings: number[], front: boolean) => {
    let best: { x: number; y: number; cost: number } | null = null;
    for (let a = 0; a < 360; a += 15) {
      const dx = Math.sin((a * Math.PI) / 180), dy = -Math.cos((a * Math.PI) / 180);
      for (const ring of rings) {
        let r = 5;
        while (r < 700 && obstacleDistanceCm(it, it.x + dx * r, it.y + dy * r) < ring) r += 5;
        const px = it.x + dx * r, py = it.y + dy * r;
        if ((front && !face(px, py)) || !canStand(area, px, py) || !seen(px, py) || !path(px, py)) continue;
        const cost = Math.hypot(px - cur.x, py - cur.y);
        if (!best || cost < best.cost) best = { x: px, y: py, cost };
      }
    }
    return best;
  };
  const rings = [want, want + 30, want + 60];
  let best = nearest(rings, true);
  // с лица на нужном расстоянии тесно — подходим ближе (дальнее из возможных); и лишь потом, как прежде, любая сторона
  if (flat) {
    for (const k of [0.75, 0.55]) best ??= nearest([Math.max(FRAME_NEAR_CM, want * k)], true);
    best ??= nearest(rings, false);
  }
  if (best) return { x: best.x, y: best.y, rot: aim(best.x, best.y), kind: "move", item: it };
  return { x: cur.x, y: cur.y, rot: aim(cur.x, cur.y), kind: "none", item: it };
}

