// СТАРТ «ПРОГУЛКИ» В КОМНАТЕ С КОНТУРОМ (T-20261209-a2-noch, лист e053; все комнаты туров по плану объявления): точка — ВНУТРИ контура, отступ от стен
// 0,6 м; взгляд — на мебель или середину комнаты; в средней части кадра нет стены ближе 1 м («голая стена во весь экран»); не в окно.
// Прежний выбор шёл по прямоугольнику охвата комнаты: у непрямой комнаты его середина бывает за стеной, и кадр упирался в стену в 40 см.
// Чистые функции без three.js (тест `tests/unit/walk-start.test.ts`). Комнаты без контура (демо) сюда не попадают — их старт настроен отдельно.
import { insidePoly, type Pt } from "@/lib/viewer3d/poly-geometry";

export interface StartItem { x: number; y: number; wCm: number; dCm: number; rot: number; hCm?: number; elevCm?: number }
export interface StartOpening { edge?: number; offsetCm: number; widthCm: number; kind: string; isEntrance?: boolean }
export interface StartInput {
  poly: readonly Pt[];
  openings: readonly StartOpening[];
  /** Мебель комнаты, в которую нельзя вставать и на которую смотрят (без ковров и плоского). */
  items: readonly StartItem[];
  /** Телевизоры — не ближе `TV_MIN_CM` к экрану. */
  tvs?: readonly StartItem[];
  /** Можно ли стоять (зона прогулки движка). */
  canStand: (x: number, y: number) => boolean;
}
export interface StartFrame { x: number; y: number; target: { x: number; y: number } }

/** Отступ от стен по ступеням: 0,6 м; не помещается (санузел, узкий коридор) — меньше. */
export const START_WALL_CM = [60, 45, 30];
/** Ближайшая стена в средней части кадра по ступеням: 1 м; тесная комната — 0,7 м. */
export const START_VIEW_CM = [100, 70];
/** Лучи средней части кадра, градусы от взгляда (на телефоне горизонтальный угол ≈ 40°). */
export const VIEW_RAYS_DEG = [-18, 0, 18];
const STEP_CM = 20;
const ITEM_GAP_CM = 40;
const TV_MIN_CM = 150;
/** Края кадра на ПК (горизонтальный угол ≈ 65°): стена ближе `SIDE_NEAR_CM` по краю — штраф. */
const SIDE_RAYS_DEG = [-30, 30];
const SIDE_NEAR_CM = 120;
/** Предмет по верху не ниже этого и ближе `TALL_NEAR_CM` по курсу закрывает кадр как стена (холодильник, пенал, шкаф). */
const TALL_CM = 140;
const TALL_NEAR_CM = 150;
/** До цели взгляда по ступеням: 1 м; комната меньше — 0,4 м. */
const TARGET_MIN_CM = [100, 40];

const segDist = (x: number, y: number, a: Pt, b: Pt): number => {
  const vx = b[0] - a[0], vy = b[1] - a[1], l2 = vx * vx + vy * vy;
  const t = l2 === 0 ? 0 : Math.max(0, Math.min(1, ((x - a[0]) * vx + (y - a[1]) * vy) / l2));
  return Math.hypot(x - (a[0] + vx * t), y - (a[1] + vy * t));
};
export const wallDist = (poly: readonly Pt[], x: number, y: number): number => Math.min(...poly.map((p, i) => segDist(x, y, p, poly[(i + 1) % poly.length]!)));

/** Первая стена контура по взгляду (`heading` — как у вьюера: 0 — к +y, 90 — к +x): расстояние, номер ребра и место вдоль ребра. */
export function wallHit(poly: readonly Pt[], x: number, y: number, heading: number): { dist: number; edge: number; u: number } | null {
  const h = (heading * Math.PI) / 180, dx = Math.sin(h), dy = Math.cos(h);
  let best: { dist: number; edge: number; u: number } | null = null;
  for (let i = 0; i < poly.length; i++) {
    const p = poly[i]!, q = poly[(i + 1) % poly.length]!;
    const ex = q[0] - p[0], ey = q[1] - p[1];
    const det = dx * ey - dy * ex;
    if (Math.abs(det) < 1e-9) continue;
    const t = ((p[0] - x) * ey - (p[1] - y) * ex) / det;
    const k = ((p[0] - x) * dy - (p[1] - y) * dx) / det;
    if (t > 0 && k >= 0 && k <= 1 && (!best || t < best.dist)) best = { dist: t, edge: i, u: k * Math.hypot(ex, ey) };
  }
  return best;
}

/** Взгляд по этому лучу упирается в окно (проём `window` того ребра, в которое попал луч). */
export const hitsWindow = (hit: { edge: number; u: number } | null, openings: readonly StartOpening[]): boolean =>
  !!hit && openings.some((o) => o.kind === "window" && o.edge === hit.edge && hit.u >= o.offsetCm && hit.u <= o.offsetCm + o.widthCm);

/** Расстояние до прямоугольника предмета (поворот — как у `placeGroup`). */
function itemDist(o: StartItem, x: number, y: number): number {
  const a = (-o.rot * Math.PI) / 180, dx = x - o.x, dy = y - o.y;
  const lx = dx * Math.cos(a) - dy * Math.sin(a), ly = dx * Math.sin(a) + dy * Math.cos(a);
  return Math.hypot(Math.max(Math.abs(lx) - o.wCm / 2, 0), Math.max(Math.abs(ly) - o.dCm / 2, 0));
}

/** Середина контура по площади (не середина охвата). */
function centroid(poly: readonly Pt[]): { x: number; y: number } {
  let a = 0, cx = 0, cy = 0;
  for (let i = 0; i < poly.length; i++) {
    const p = poly[i]!, q = poly[(i + 1) % poly.length]!;
    const k = p[0] * q[1] - q[0] * p[1];
    a += k; cx += (p[0] + q[0]) * k; cy += (p[1] + q[1]) * k;
  }
  return Math.abs(a) < 1e-6 ? { x: poly[0]![0], y: poly[0]![1] } : { x: cx / (3 * a), y: cy / (3 * a) };
}

const doorCentres = (poly: readonly Pt[], openings: readonly StartOpening[]): { x: number; y: number; entrance: boolean }[] =>
  openings.filter((o) => o.kind !== "window").flatMap((o) => {
    const i = o.edge ?? -1, p = poly[i], q = poly[(i + 1) % poly.length];
    if (!p || !q) return [];
    const len = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1, k = (o.offsetCm + o.widthCm / 2) / len;
    return [{ x: p[0] + (q[0] - p[0]) * k, y: p[1] + (q[1] - p[1]) * k, entrance: !!o.isEntrance }];
  });

export function startFrame({ poly, openings, items, tvs = [], canStand }: StartInput): StartFrame | null {
  const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
  const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
  const grid = (can: (x: number, y: number) => boolean): { x: number; y: number; wall: number }[] => {
    const out: { x: number; y: number; wall: number }[] = [];
    // санузел с ванной, унитазом и машинкой оставляет считанные клетки — не нашли крупной сеткой, ищем мелкой
    for (const step of [STEP_CM, STEP_CM / 2]) {
      for (let x = x0 + step / 2; x < x1; x += step) {
        for (let y = y0 + step / 2; y < y1; y += step) {
          if (!insidePoly(poly, x, y)) continue;
          const wall = wallDist(poly, x, y);
          if (wall >= START_WALL_CM[START_WALL_CM.length - 1]! && can(x, y)) out.push({ x, y, wall });
        }
      }
      if (out.length) break;
    }
    return out;
  };
  let inside = grid(canStand);
  // весь пол тесной комнаты под сантехникой: глаз (162 см) выше низких предметов — встаём над ними, высокое по-прежнему преграда.
  // Иначе прежний выбор ставил камеру в дверном проёме, и кадр был сплошной стеной (лист e022, санузел)
  if (!inside.length) inside = grid((x, y) => items.every((o) => (o.elevCm ?? 0) + (o.hCm ?? 0) < TALL_CM || itemDist(o, x, y) >= 15));
  if (!inside.length) return null;
  // подальше от мебели и экрана; не осталось ни одной точки — мебелью комната занята вся, берём все внутренние
  const free = inside.filter((s) => items.every((o) => itemDist(o, s.x, s.y) >= ITEM_GAP_CM) && tvs.every((t) => itemDist(t, s.x, s.y) >= TV_MIN_CM));
  const spots = free.length ? free : inside;

  const mid = centroid(poly);
  const big = [...items].sort((a, b) => b.wCm * b.dCm - a.wCm * a.dCm)[0];
  const mass = items.reduce((s, o) => ({ x: s.x + o.x * o.wCm * o.dCm, y: s.y + o.y * o.wCm * o.dCm, w: s.w + o.wCm * o.dCm }), { x: 0, y: 0, w: 0 });
  const targets: { x: number; y: number; bonus: number }[] = [{ ...mid, bonus: 0 }];
  if (mass.w > 0) targets.push({ x: mass.x / mass.w, y: mass.y / mass.w, bonus: 40 });
  if (big) targets.push({ x: big.x, y: big.y, bonus: 40 });
  // дальние углы — для коридора и комнаты без мебели: из середины на середину смотреть нечем
  const corners = poly.map((p) => ({ x: p[0], y: p[1], bonus: -60 }));
  const doors = doorCentres(poly, openings);

  const score = (s: { x: number; y: number }, t: { x: number; y: number; bonus: number }, minWall: number, minLen: number): number | null => {
    const dx = t.x - s.x, dy = t.y - s.y;
    if (Math.hypot(dx, dy) < minLen) return null;
    const heading = (Math.atan2(dx, dy) * 180) / Math.PI;
    const hits = VIEW_RAYS_DEG.map((d) => wallHit(poly, s.x, s.y, heading + d));
    if (hits.some((h) => !h || h.dist < minWall)) return null;
    let furniture = 0, close = 0;
    for (const o of items) {
      const diff = Math.abs((((Math.atan2(o.x - s.x, o.y - s.y) * 180) / Math.PI - heading + 540) % 360) - 180);
      const d = itemDist(o, s.x, s.y);
      if (diff <= 30 && d >= 80 && d <= 700) furniture += Math.min((o.wCm * o.dCm) / 10_000, 3) * 80;
      if (diff <= 35 && d < 80) close = -300;
      else if (diff <= 25 && d < TALL_NEAR_CM && (o.elevCm ?? 0) + (o.hCm ?? 0) >= TALL_CM) close = Math.min(close, -250);
    }
    const sides = SIDE_RAYS_DEG.filter((a) => { const h = wallHit(poly, s.x, s.y, heading + a); return !h || h.dist < SIDE_NEAR_CM; }).length * -120;
    const window = (hitsWindow(hits[1]!, openings) ? -350 : 0) + [hits[0]!, hits[2]!].filter((h) => hitsWindow(h, openings)).length * -100;
    const door = doors.some((d) => Math.hypot(d.x - s.x, d.y - s.y) <= 130) ? (doors.some((d) => d.entrance && Math.hypot(d.x - s.x, d.y - s.y) <= 130) ? 120 : 80) : 0;
    return Math.min(hits[1]!.dist, 500) * 0.6 + Math.min(furniture, 400) + door + t.bonus + window + close + sides;
  };

  for (const minLen of TARGET_MIN_CM) {
    for (const minWall of [...START_VIEW_CM, 0]) {
      for (const margin of START_WALL_CM) {
        let best: StartFrame | null = null, top = -Infinity;
        for (const s of spots) {
          if (s.wall < margin) continue;
          for (const t of [...targets, ...corners]) {
            const v = score(s, t, minWall, minLen);
            if (v !== null && v > top) { top = v; best = { x: s.x, y: s.y, target: { x: t.x, y: t.y } }; }
          }
        }
        if (best) return best;
      }
    }
  }
  return null;
}
