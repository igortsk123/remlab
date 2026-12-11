// СТАРТ «ПРОГУЛКИ» В КОМНАТЕ С КОНТУРОМ (T-20261209-a2-noch, лист e053; все комнаты туров по плану объявления): точка — ВНУТРИ контура, отступ от стен
// 0,6 м; взгляд — на мебель или середину комнаты; в средней части кадра нет стены ближе 1 м («голая стена во весь экран»); не в окно.
// Прежний выбор шёл по прямоугольнику охвата комнаты: у непрямой комнаты его середина бывает за стеной, и кадр упирался в стену в 40 см.
// Чистые функции без three.js (тест `tests/unit/walk-start.test.ts`). Комнаты без контура (демо) сюда не попадают — их старт настроен отдельно.
import { insidePoly, type Pt } from "@/lib/viewer3d/poly-geometry";
import TIGHT from "@/tools/scout/rules/progulka-tesnye.json";

export interface StartItem { x: number; y: number; wCm: number; dCm: number; rot: number; hCm?: number; elevCm?: number }
export interface StartOpening { edge?: number; offsetCm: number; widthCm: number; kind: string; isEntrance?: boolean; hinge?: string; swingCm?: number; double?: boolean }
export interface StartInput {
  poly: readonly Pt[];
  openings: readonly StartOpening[];
  /** Мебель комнаты, в которую нельзя вставать и на которую смотрят (без ковров и плоского). */
  items: readonly StartItem[];
  /** Телевизоры — не ближе `TV_MIN_CM` к экрану. */
  tvs?: readonly StartItem[];
  /** Можно ли стоять (зона прогулки движка). */
  canStand: (x: number, y: number) => boolean;
  /** Тесный санузел или кладовка (`isTightRoom`) — сперва пробуем встать в дверной проём. */
  tight?: boolean;
  /** На сколько градусов приоткрыты межкомнатные двери (`opening-ir.ts:getDoorLeafDeg`). */
  leafDeg?: number;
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

// ТЕСНЫЙ САНУЗЕЛ И КЛАДОВКА (T-20261210-a4-kamera, владелец TG 4468): камера — в дверном проёме этой комнаты, взгляд внутрь.
// Пороги и выключатель — `tools/scout/rules/progulka-tesnye.json`.
export type TightRules = Pick<typeof TIGHT, "doorway" | "max_area_m2" | "kinds" | "title_re" | "min_view_cm">;

/** Площадь из подписи комнаты («Санузел 3.0 м²»); подписи нет — null. */
export function labelAreaM2(title: string): number | null {
  const m = /(\d+(?:[.,]\d+)?)\s*м²/.exec(title);
  return m ? Number(m[1]!.replace(",", ".")) : null;
}

const polyAreaM2 = (poly: readonly Pt[]): number =>
  Math.abs(poly.reduce((s, p, i) => { const q = poly[(i + 1) % poly.length]!; return s + p[0] * q[1] - q[0] * p[1]; }, 0)) / 20_000;

export function isTightRoom(room: { kind: string; titleRu: string; poly?: readonly Pt[] }, rules: TightRules = TIGHT): boolean {
  if (!rules.doorway) return false;
  if (!rules.kinds.includes(room.kind) && !new RegExp(rules.title_re, "i").test(room.titleRu)) return false;
  const area = labelAreaM2(room.titleRu) ?? (room.poly ? polyAreaM2(room.poly) : null);
  return area !== null && area <= rules.max_area_m2;
}

/** Ребро проёма: начало, орт вдоль и орт внутрь комнаты. */
export function openingEdge(poly: readonly Pt[], o: StartOpening): { p: Pt; ux: number; uy: number; nx: number; ny: number } | null {
  const i = o.edge ?? -1, p = poly[i], q = poly[(i + 1) % poly.length];
  if (!p || !q) return null;
  const len = Math.hypot(q[0] - p[0], q[1] - p[1]) || 1, ux = (q[0] - p[0]) / len, uy = (q[1] - p[1]) / len;
  const mid = o.offsetCm + o.widthCm / 2;
  const inward = insidePoly(poly, p[0] + ux * mid - uy * 3, p[1] + uy * mid + ux * 3) ? 1 : -1;
  return { p, ux, uy, nx: -uy * inward, ny: ux * inward };
}

/**
 * Створки открытых дверей отрезками на полу (петля — первая точка; петли и поворот — как у `opening-ir.ts:doorIR`). По умолчанию — только
 * открытые ВНУТРЬ комнаты (взгляд из проёма, `sightCm`); `withOutward` — ещё и наружу (`swingCm === 0`, полотно в соседней комнате):
 * так «Прогулка» ставит створки преградой шагу (`walk.ts:walkArea`). Входная дверь закрыта — створки нет.
 */
export function leafSegments(poly: readonly Pt[], openings: readonly StartOpening[], leafDeg: number, withOutward = false): [Pt, Pt][] {
  const a = (leafDeg * Math.PI) / 180;
  return openings.flatMap((o): [Pt, Pt][] => {
    const out = o.swingCm === 0;
    const e = o.kind === "door" && !o.isEntrance && (withOutward || !out) ? openingEdge(poly, o) : null;
    if (!e) return [];
    // как `opening-ir.ts:isDoubleDoor`: дуга короче 0,6 ширины — две створки; наружу дуги нет, там двустворчатость — флаг `double`
    const double = o.double === true || (!!o.swingCm && o.swingCm <= o.widthCm * 0.6);
    const len = double ? o.widthCm / 2 : o.widthCm;
    const s = out ? -1 : 1;
    const leaf = (u: number, dir: 1 | -1): [Pt, Pt] => {
      const hx = e.p[0] + e.ux * u, hy = e.p[1] + e.uy * u;
      return [[hx, hy], [hx + (e.ux * dir * Math.cos(a) + e.nx * s * Math.sin(a)) * len, hy + (e.uy * dir * Math.cos(a) + e.ny * s * Math.sin(a)) * len]];
    };
    if (double) return [leaf(o.offsetCm, 1), leaf(o.offsetCm + o.widthCm, -1)];
    return [o.hinge === "right" ? leaf(o.offsetCm + o.widthCm, -1) : leaf(o.offsetCm, 1)];
  });
}

/** До стены или открытой створки по лучу взгляда, см (луч никуда не попал — null). */
export function sightCm(poly: readonly Pt[], leaves: readonly [Pt, Pt][], x: number, y: number, heading: number): number | null {
  let best = wallHit(poly, x, y, heading)?.dist ?? null;
  for (const [p, q] of leaves) {
    const hit = wallHit([p, q], x, y, heading)?.dist;
    if (hit !== undefined && (best === null || hit < best)) best = hit;
  }
  return best;
}

const DOOR_DEPTH_CM = [2, 5, 10, 15, 20, 25, 30, 35, 40];
const DOOR_TURN_DEG = 50;
/** Цель взгляда из проёма не дальше этого: вьюер наклоняет камеру по расстоянию до цели, и сантехника с полом попадают в кадр,
 *  а не одна пустая стена над ними. */
const DOOR_AIM_CM = 110;

/** Предмет ближе этого по курсу закрывает кадр из проёма. */
const DOOR_ITEM_NEAR_CM = 50;

/** Ближе этого к высокому предмету камера не встаёт ни в каком режиме. */
const EYE_GAP_CM = 5;
/** Шаг поиска запасной точки внутри контура. */
const FALLBACK_STEP_CM = 5;

/** Камера не в высоком предмете (шкаф, пенал, холодильник) — обязательно и в запасном режиме (приёмка Codex 10.12). */
const clearOfTall = (items: readonly StartItem[], x: number, y: number): boolean =>
  items.every((o) => (o.elevCm ?? 0) + (o.hCm ?? 0) < TALL_CM || itemDist(o, x, y) >= EYE_GAP_CM);

/** Точка внутри контура и не в высоком предмете: середина по площади, не годится (у непрямой комнаты она за стеной) — самая дальняя
 *  от стен; такой нет — null. */
function pointInside(poly: readonly Pt[], items: readonly StartItem[]): { x: number; y: number } | null {
  const ok = (x: number, y: number): boolean => insidePoly(poly, x, y) && clearOfTall(items, x, y);
  const c = centroid(poly);
  if (ok(c.x, c.y)) return c;
  const xs = poly.map((p) => p[0]), ys = poly.map((p) => p[1]);
  let best: { x: number; y: number } | null = null, top = 0;
  for (let x = Math.min(...xs) + FALLBACK_STEP_CM / 2; x < Math.max(...xs); x += FALLBACK_STEP_CM) {
    for (let y = Math.min(...ys) + FALLBACK_STEP_CM / 2; y < Math.max(...ys); y += FALLBACK_STEP_CM) {
      const wall = wallDist(poly, x, y);
      if (wall > top && ok(x, y)) { top = wall; best = { x, y }; }
    }
  }
  return best;
}

/** Точка в дверном проёме с самым свободным взглядом внутрь; ни из одной двери не видно дальше `min_view_cm` — null.
 *  `lastResort` — комната так мала, что внутри встать некуда (кладовка глубиной 55 см): любой порог, без `canStand` и `min_view_cm`;
 *  прежний запасной выбор ставил камеру снаружи, за створку двери соседней комнаты, и кадр был сплошным серым. Внутри контура и не
 *  в высоком предмете точка обязана быть и тогда. */
export function doorwayFrame({ poly, openings, items, canStand, leafDeg = 30 }: StartInput, rules: TightRules = TIGHT, lastResort = false): StartFrame | null {
  const leaves = leafSegments(poly, openings, leafDeg);
  let best: StartFrame | null = null, top = -Infinity;
  for (const o of openings) {
    if (o.kind === "window" || o.kind === "balcony") continue;
    const e = openingEdge(poly, o);
    if (!e) continue;
    const side = Math.max(o.widthCm / 2 - 8, 0);
    for (const shift of [0, -side / 2, side / 2, -side, side]) {
      for (const depth of DOOR_DEPTH_CM) {
        const u = o.offsetCm + o.widthCm / 2 + shift;
        const x = e.p[0] + e.ux * u + e.nx * depth, y = e.p[1] + e.uy * u + e.ny * depth;
        if (!insidePoly(poly, x, y) || !clearOfTall(items, x, y) || (!lastResort && !canStand(x, y))) continue;
        const straight = (Math.atan2(e.nx, e.ny) * 180) / Math.PI;
        for (let turn = -DOOR_TURN_DEG; turn <= DOOR_TURN_DEG; turn += 5) {
          const heading = straight + turn;
          const rays = VIEW_RAYS_DEG.map((d) => sightCm(poly, leaves, x, y, heading + d));
          if (rays.some((r) => r === null)) continue;
          const view = Math.min(...(rays as number[]));
          if (!lastResort && view < rules.min_view_cm) continue;
          let furniture = 0, near = 0;
          for (const it of items) {
            const diff = Math.abs((((Math.atan2(it.x - x, it.y - y) * 180) / Math.PI - heading + 540) % 360) - 180);
            const d = itemDist(it, x, y);
            if (diff <= 30) furniture += 30;
            if (diff <= 45 && d < DOOR_ITEM_NEAR_CM) near = Math.min(near, (it.elevCm ?? 0) + (it.hCm ?? 0) >= TALL_CM ? -150 : -80);
          }
          const window = hitsWindow(wallHit(poly, x, y, heading), openings) ? -100 : 0;
          const value = Math.min(view, 220) + Math.min(furniture, 60) + near + window - Math.abs(turn) * 0.5 - depth * 0.5 - Math.abs(shift) * 0.3;
          if (value > top) {
            const far = Math.min(wallHit(poly, x, y, heading)?.dist ?? DOOR_AIM_CM, DOOR_AIM_CM), h = (heading * Math.PI) / 180;
            top = value;
            best = { x, y, target: { x: x + Math.sin(h) * far, y: y + Math.cos(h) * far } };
          }
        }
      }
    }
  }
  // у комнаты нет ни одной двери на контуре (дыра в чтении листа) — из середины в самую дальнюю сторону
  const c = !best && lastResort ? pointInside(poly, items) : null;
  if (c) {
    for (let heading = 0; heading < 360; heading += 15) {
      const view = sightCm(poly, leaves, c.x, c.y, heading) ?? 0, h = (heading * Math.PI) / 180, far = Math.min(view, DOOR_AIM_CM);
      if (view > top) { top = view; best = { x: c.x, y: c.y, target: { x: c.x + Math.sin(h) * far, y: c.y + Math.cos(h) * far } }; }
    }
  }
  return best;
}

export function startFrame(input: StartInput): StartFrame | null {
  const old = insideFrame(input);
  if (!input.tight) return old;
  const door = doorwayFrame(input);
  // ПРАВИЛО НЕ УХУДШАЕТ НИ ОДНУ КОМНАТУ: от двери стена в середине кадра ближе, чем из прежней точки, — остаётся прежняя
  if (door && old && frameSightCm(input, old) > frameSightCm(input, door)) return old;
  return door ?? old ?? doorwayFrame(input, TIGHT, true);
}

/** До ближайшей стены или створки в середине кадра (лучи `VIEW_RAYS_DEG`) — мерка «в упор», см. */
export function frameSightCm({ poly, openings, leafDeg = 30 }: StartInput, f: StartFrame): number {
  const heading = (Math.atan2(f.target.x - f.x, f.target.y - f.y) * 180) / Math.PI, leaves = leafSegments(poly, openings, leafDeg);
  return Math.min(...VIEW_RAYS_DEG.map((d) => sightCm(poly, leaves, f.x, f.y, heading + d) ?? 0));
}

function insideFrame({ poly, openings, items, tvs = [], canStand }: StartInput): StartFrame | null {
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
