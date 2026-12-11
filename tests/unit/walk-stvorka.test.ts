// «Прогулка» тура: открытая створка двери — тонкая преграда для шага и пути «иди сюда» (T-20261211-stvorka; находка Codex, ход 58).
// Угол и сторону створки берём там же, где их берёт показ 3D: `walkDoorLeafDeg` (угол в прогулке) и `leafSegments` (петли, сторона).
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import type { Apartment, Room } from "@/contracts/apartment";
import { walkDoorLeafDeg } from "@/lib/viewer3d/opening-ir";
import { BODY_CM, canStand, clearStartOfLeaves, nearOpenLeaf, nearestStandable, walkArea } from "@/lib/viewer3d/walk";
import { followRoute, newRoute, planRoute, slideStep, type Pt } from "@/lib/viewer3d/walk-motion";
import { leafSegments, startFrame } from "@/lib/viewer3d/walk-start";

const rect = (id: string, x: number, y: number, w: number, d: number, polyOpenings: object[]): Room =>
  ({ id, kind: "living", titleRu: id, titleEn: id, x, y, w, d, heightCm: 270, openings: [],
    poly: [[x, y], [x + w, y], [x + w, y + d], [x, y + d]], polyOpenings }) as unknown as Room;
const boxed = (id: string, x: number, y: number, w: number, d: number, openings: object[]): Room =>
  ({ id, kind: "living", titleRu: id, titleEn: id, x, y, w, d, heightCm: 270, openings }) as unknown as Room;
/** Одна комната — «комната без соседей» (3D рисует её двери закрытыми), поэтому для проверок створки ставим соседа вплотную. */
const apt = (...rooms: Room[]): Apartment =>
  ({ rooms: rooms.length > 1 ? rooms : [rooms[0]!, rect("nb", rooms[0]!.x + rooms[0]!.w + 10, rooms[0]!.y, 100, rooms[0]!.d, [])] }) as unknown as Apartment;
const alone = (room: Room): Apartment => ({ rooms: [room] }) as unknown as Apartment;

/** Пример Codex (ход 58): комната 300×400, дверь на ребре 1, смещение 150, ширина 80, угол 99°. */
const door = { kind: "door", edge: 1, offsetCm: 150, widthCm: 80 };
const POLY: [number, number][] = [[0, 0], [300, 0], [300, 400], [0, 400]];
const leaf = (): [Pt2, Pt2] => leafSegments(POLY, [door], walkDoorLeafDeg())[0]!;
type Pt2 = [number, number];

const cross = (a: Pt, b: Pt, [p, q]: [Pt2, Pt2]): boolean => {
  const o = (u: Pt, v: Pt, w: Pt): number => (v.x - u.x) * (w.y - u.y) - (v.y - u.y) * (w.x - u.x);
  const P = { x: p[0], y: p[1] }, Q = { x: q[0], y: q[1] };
  return o(a, b, P) * o(a, b, Q) < 0 && o(P, Q, a) * o(P, Q, b) < 0;
};
const crossings = (path: Pt[], l: [Pt2, Pt2]): number => path.slice(1).filter((p, i) => cross(path[i]!, p, l)).length;

/** Идём по пути «иди сюда» кадр за кадром, как тап по полу: след, конечная точка и расстояние до цели (planRoute сам отдаёт путь к ближайшей достижимой точке — `not.toBeNull` цели не доказывает). */
function walkTo(area: ReturnType<typeof walkArea>, from: Pt, to: Pt): { trail: Pt[]; end: Pt; miss: number } {
  const plan = planRoute(area, from, to);
  const trail: Pt[] = [from];
  if (!plan) return { trail, end: from, miss: Math.hypot(to.x - from.x, to.y - from.y) };
  const route = newRoute(plan);
  let pos = from;
  for (let k = 0; k < 400; k++) {
    const r = followRoute(area, pos, route, 12);
    trail.push(r.pos);
    pos = r.pos;
    if (r.done) break;
  }
  return { trail, end: pos, miss: Math.hypot(to.x - pos.x, to.y - pos.y) };
}

describe("створка двери — преграда в прогулке", () => {
  const A = { x: 240, y: 110 }, B = { x: 240, y: 175 };

  it("пример Codex: угол 99° и створка действительно лежит поперёк прямого пути", () => {
    expect(walkDoorLeafDeg()).toBe(99);
    expect(cross(A, B, leaf())).toBe(true);
  });

  it("путь «иди сюда» (240,110)→(240,175) обходит полотно и доходит до цели", () => {
    const area = walkArea(apt(rect("a", 0, 0, 300, 400, [door])));
    const route = planRoute(area, A, B);
    expect(route).not.toBeNull();
    expect(route!.at(-1)).toEqual(B);
    expect(crossings([A, ...route!], leaf())).toBe(0);
  });

  it("шаги по пути кадр за кадром тоже не проходят сквозь полотно, и человек доходит", () => {
    const area = walkArea(apt(rect("a", 0, 0, 300, 400, [door])));
    const route = newRoute(planRoute(area, A, B)!);
    let pos: Pt = A;
    const trail: Pt[] = [A];
    for (let k = 0; k < 80; k++) {
      const r = followRoute(area, pos, route, 12);
      trail.push(r.pos);
      pos = r.pos;
      if (r.done) break;
    }
    expect(crossings(trail, leaf())).toBe(0);
    expect(Math.hypot(pos.x - B.x, pos.y - B.y)).toBeLessThan(5);
  });

  it("шаг прямо в полотно упирается (не проходит насквозь), а не телепортируется на другую сторону", () => {
    const area = walkArea(apt(rect("a", 0, 0, 300, 400, [door])));
    let pos: Pt = A;
    const trail: Pt[] = [A];
    for (let k = 0; k < 40; k++) { pos = slideStep(area, pos, 0, 10); trail.push(pos); }
    expect(crossings(trail, leaf())).toBe(0);
    expect(pos.y).toBeLessThan(150);
  });

  it("обе петли и коробочная комната (без контура) — то же самое", () => {
    for (const hinge of [undefined, "right"] as const) {
      const d = { ...door, ...(hinge ? { hinge } : {}) };
      const l = leafSegments(POLY, [d], walkDoorLeafDeg())[0]!;
      const area = walkArea(apt(rect("a", 0, 0, 300, 400, [d])));
      const [h, e] = l;
      // точки по обе стороны полотна, возле его середины
      const mx = (h[0] + e[0]) / 2, my = (h[1] + e[1]) / 2;
      const from: Pt = { x: mx - 30, y: my - 30 }, to: Pt = { x: mx - 30, y: my + 30 };
      const route = planRoute(area, from, to);
      expect(route, `hinge=${hinge}`).not.toBeNull();
      expect(crossings([from, ...route!], l), `hinge=${hinge}`).toBe(0);
    }
    // коробка: дверь в восточной стене, смещение отсчитывается с юга на север — то же полотно, что у контура
    const box = walkArea(apt(boxed("a", 0, 0, 300, 400, [{ kind: "door", wall: "east", offsetCm: 150, widthCm: 80 }])));
    const route = planRoute(box, A, B);
    expect(route).not.toBeNull();
    expect(crossings([A, ...route!], leaf())).toBe(0);
  });

  it("створка наружу: полотно стоит в соседней комнате, и путь там его обходит", () => {
    const out = { ...door, swingCm: 0 };
    const back = { kind: "opening", edge: 3, offsetCm: 170, widthCm: 80 };
    const area = walkArea(apt(rect("a", 0, 0, 300, 400, [out]), rect("b", 325, 0, 300, 400, [back])));
    const l = leafSegments(POLY, [out], walkDoorLeafDeg(), true)[0]!;
    expect(l[1][0]).toBeGreaterThan(300); // уходит за стену, в комнату b
    const from: Pt = { x: 360, y: 100 }, to: Pt = { x: 360, y: 185 };
    expect(cross(from, to, l)).toBe(true);
    const route = planRoute(area, from, to);
    expect(route).not.toBeNull();
    expect(crossings([from, ...route!], l)).toBe(0);
  });

  it("сама дверь по-прежнему проходима: из комнаты в комнату через проём", () => {
    const area = walkArea(apt(rect("a", 0, 0, 300, 400, [door]), rect("b", 325, 0, 300, 400, [{ kind: "opening", edge: 3, offsetCm: 170, widthCm: 80 }])));
    const route = planRoute(area, { x: 150, y: 190 }, { x: 475, y: 190 });
    expect(route?.at(-1)).toEqual({ x: 475, y: 190 });
  });

  // иначе человека заперло бы: полотно лежит поперёк всей полосы, где вообще можно стоять
  describe("узкая комната: створка не запирает проход", () => {
    const walk = (area: ReturnType<typeof walkArea>, from: Pt, to: Pt): Pt => {
      const route = planRoute(area, from, to);
      expect(route).not.toBeNull();
      const st = newRoute(route!);
      let pos = from;
      for (let k = 0; k < 200; k++) { const r = followRoute(area, pos, st, 12); pos = r.pos; if (r.done) break; }
      return pos;
    };

    it("100 × 400, дверь 80 в длинной стене: с одного конца в другой можно", () => {
      const area = walkArea(apt(rect("n", 0, 0, 100, 400, [door].map((o) => ({ ...o, edge: 1 })))));
      expect(canStand(area, 50, 60)).toBe(true);
      expect(canStand(area, 50, 340)).toBe(true);
      const end = walk(area, { x: 50, y: 60 }, { x: 50, y: 340 });
      expect(Math.hypot(end.x - 50, end.y - 340)).toBeLessThan(5);
    });

    it("в обратную сторону — тоже, и коробочная комната того же размера", () => {
      const poly = walkArea(apt(rect("n", 0, 0, 100, 400, [door])));
      const end = walk(poly, { x: 50, y: 340 }, { x: 50, y: 60 });
      expect(Math.hypot(end.x - 50, end.y - 60)).toBeLessThan(5);
      const box = walkArea(apt(boxed("n", 0, 0, 100, 400, [{ kind: "door", wall: "east", offsetCm: 150, widthCm: 80 }])));
      const end2 = walk(box, { x: 50, y: 60 }, { x: 50, y: 340 });
      expect(Math.hypot(end2.x - 50, end2.y - 340)).toBeLessThan(5);
    });
  });

  describe("комнаты до 3 м²: проход остаётся", () => {
    const walk = (area: ReturnType<typeof walkArea>, from: Pt, to: Pt): Pt => {
      const route = planRoute(area, from, to);
      expect(route).not.toBeNull();
      const st = newRoute(route!);
      let pos = from;
      for (let k = 0; k < 200; k++) { const r = followRoute(area, pos, st, 12); pos = r.pos; if (r.done) break; }
      return pos;
    };

    it("санузел 120 × 250 (3,0 м²), дверь 70 внутрь: от двери вглубь и обратно", () => {
      const wc = { kind: "door", edge: 1, offsetCm: 90, widthCm: 70 };
      const area = walkArea(apt(rect("wc", 0, 0, 120, 250, [wc])));
      for (const [from, to] of [[{ x: 50, y: 30 }, { x: 50, y: 215 }], [{ x: 50, y: 215 }, { x: 50, y: 30 }]] as [Pt, Pt][]) {
        expect(canStand(area, from.x, from.y), JSON.stringify(from)).toBe(true);
        const end = walk(area, from, to);
        expect(Math.hypot(end.x - to.x, end.y - to.y)).toBeLessThan(5);
      }
    });

    it("кладовка 150 × 200 (3,0 м²) с дверью посередине длинной стены", () => {
      const room = { kind: "door", edge: 1, offsetCm: 60, widthCm: 80 };
      const area = walkArea(apt(rect("c", 0, 0, 150, 200, [room])));
      const end = walk(area, { x: 40, y: 30 }, { x: 40, y: 170 });
      expect(Math.hypot(end.x - 40, end.y - 170)).toBeLessThan(5);
    });
  });

  // приёмка 306 P1-2: полотно вместе с мебелью не должно отрезать часть комнаты от остальной квартиры (e033, e078)
  describe("полотно не запирает камеру", () => {
    const back = { kind: "opening", edge: 3, offsetCm: 150, widthCm: 80 };
    const flat = (): Apartment => apt(rect("a", 0, 0, 300, 400, [door]), rect("b", 325, 0, 300, 400, [back]));

    it("кровать поперёк комнаты запирает закуток между стеной и концом полотна — полотно снимается, путь есть", () => {
      const [, end] = leaf();
      expect(walkArea(flat()).leaves).toHaveLength(1);
      // кровать закрывает проход мимо свободного конца полотна: от конца до западной стены
      const bed = { x: (end[0] + 10) / 2, y: end[1], w: end[0] + 10, d: 60, rot: 0, h: 60 };
      const area = walkArea(flat(), 28, [bed]);
      expect(area.leaves ?? []).toHaveLength(0);
      for (const from of [{ x: 100, y: 40 }, { x: 100, y: 360 }]) {
        const w = walkTo(area, from, { x: 480, y: 200 });
        expect(w.miss, `из (${from.x},${from.y}): дошли до (${Math.round(w.end.x)},${Math.round(w.end.y)})`).toBeLessThan(15);
      }
      // отрицательный контроль: без снятия полотно запирает — цель не достигнута
      const locked = walkArea(flat(), 28, [bed], undefined, { relax: false });
      expect(locked.leaves).toHaveLength(1);
      expect(walkTo(locked, { x: 100, y: 40 }, { x: 480, y: 200 }).miss).toBeGreaterThan(50);
    });

    it("мебель не отрезает закуток — полотно остаётся преградой", () => {
      const small = { x: 40, y: 40, w: 60, d: 60, rot: 0, h: 60 };
      expect(walkArea(flat(), 28, [small]).leaves).toHaveLength(1);
    });
  });

  // приёмка 63, P1: полотно снимает с преград только «запирает ли оно пол», а не близость конца к стене
  describe("снятие полотна — одно правило: запирает ли оно пол", () => {
    const near = { kind: "door", edge: 1, offsetCm: 50, widthCm: 80 };   // комната 300×400, смещение 50: конец полотна у северной стены
    const NP = [[0, 0], [300, 0], [300, 400], [0, 400]] as [number, number][];
    const nearLeaf = (): [Pt2, Pt2] => leafSegments(NP, [near], walkDoorLeafDeg())[0]!;
    const A2 = { x: 240, y: 30 }, B2 = { x: 240, y: 80 };

    it("комната не заперта → полотно остаётся преградой, и путь (240,30)→(240,80) его обходит и доходит", () => {
      expect(cross(A2, B2, nearLeaf())).toBe(true);   // прямая действительно поперёк полотна
      const area = walkArea(apt(rect("a", 0, 0, 300, 400, [near])));
      expect(area.leaves).toHaveLength(1);
      expect(area.openLeaves).toHaveLength(1);
      expect(canStand(area, A2.x, A2.y) && canStand(area, B2.x, B2.y)).toBe(true);
      const w = walkTo(area, A2, B2);
      expect(w.miss).toBeLessThan(5);
      expect(crossings(w.trail, nearLeaf())).toBe(0);
    });

    it("то же в коробочной комнате (без контура)", () => {
      const area = walkArea(apt(boxed("a", 0, 0, 300, 400, [{ kind: "door", wall: "east", offsetCm: 50, widthCm: 80 }])));
      expect(area.leaves).toHaveLength(1);
      expect(area.openLeaves).toHaveLength(1);
    });

    it("полотно не пропадает из преград без причины: перегородило бы пол — снимается, нет — остаётся", () => {
      const lock = walkArea(apt(rect("n", 0, 0, 100, 400, [door])));
      expect(lock.leaves ?? []).toHaveLength(0);      // узкая комната: полотно делит пол на две большие области — снято
      expect(lock.openLeaves).toHaveLength(1);
      expect(walkArea(apt(rect("a", 0, 0, 300, 400, [door]))).leaves).toHaveLength(1);   // широкая — остаётся
    });
  });

  // приёмка 306 P2: старт отодвигается от всех открытых полотен, в том числе снятых с преград (узкая комната — полотно не запирает)
  describe("открытые полотна, не ставшие преградой, — для старта", () => {
    it("узкая комната 100 × 400: преграды нет, но полотно на экране — nearOpenLeaf его знает", () => {
      const area = walkArea(apt(rect("n", 0, 0, 100, 400, [door])));
      expect(area.leaves ?? []).toHaveLength(0);
      expect(area.openLeaves).toHaveLength(1);
      const [p, q] = area.openLeaves![0]!;
      expect(nearOpenLeaf(area, (p[0] + q[0]) / 2, (p[1] + q[1]) / 2)).toBe(true);
      expect(nearOpenLeaf(area, 30, 350)).toBe(false);
    });
  });

  // приёмка 306 P1-1: полотно, закрытое в 3D (`closedLeaf`), в прогулке не преграда — иначе невидимая стена
  describe("закрытая в 3D дверь — не преграда", () => {
    const leaves = (a: Apartment): number => walkArea(a).leaves?.length ?? 0;
    const south = { kind: "door", wall: "south", offsetCm: 100, widthCm: 80 };
    const east = { kind: "door", wall: "east", offsetCm: 150, widthCm: 80 };

    it("комната без соседей: преград 0 (и по контуру, и коробкой); с соседом вплотную — полотно есть", () => {
      expect(leaves(alone(rect("a", 0, 0, 300, 400, [door])))).toBe(0);
      expect(leaves(alone(boxed("a", 0, 0, 300, 400, [east])))).toBe(0);
      expect(leaves(apt(rect("a", 0, 0, 300, 400, [door])))).toBe(1);
      expect(leaves(apt(boxed("a", 0, 0, 300, 400, [east])))).toBe(1);
    });

    it("прихожая без флага входа: дверь в южной стене (стена входа) закрыта — преграды нет; в восточной — есть", () => {
      const hall = (o: object): Room => ({ ...boxed("h", 0, 0, 300, 400, [o]), kind: "hall" }) as Room;
      expect(leaves(apt(hall(south)))).toBe(0);
      expect(leaves(apt(hall(east)))).toBe(1);
      expect(leaves(apt({ ...boxed("l", 0, 0, 300, 400, [south]), kind: "living" } as Room))).toBe(1);
    });

    it("проём с isEntrance — полотно закрыто, преграды нет", () => {
      expect(leaves(apt(rect("a", 0, 0, 300, 400, [{ ...door, isEntrance: true }])))).toBe(0);
    });
  });

  // приёмка 63, P2: заключительный контроль старта — один для всех путей выбора (основной, запасные, lastResort)
  describe("заключительный контроль старта: не ближе 10 см к полотну на экране", () => {
    const dist = (area: ReturnType<typeof walkArea>, p: { x: number; y: number }): number => Math.min(...area.openLeaves!.map(([a, b]) => {
      const vx = b[0] - a[0], vy = b[1] - a[1], t = Math.max(0, Math.min(1, ((p.x - a[0]) * vx + (p.y - a[1]) * vy) / (vx * vx + vy * vy)));
      return Math.hypot(p.x - a[0] - vx * t, p.y - a[1] - vy * t);
    }));
    const side = (l: [Pt2, Pt2], cm: number): { x: number; y: number } => {   // точка на `cm` от середины полотна, вбок
      const mx = (l[0][0] + l[1][0]) / 2, my = (l[0][1] + l[1][1]) / 2, vx = l[1][0] - l[0][0], vy = l[1][1] - l[0][1], n = Math.hypot(vx, vy);
      return { x: mx - (vy / n) * cm, y: my + (vx / n) * cm };
    };

    it("точка в 3 см от полотна (как e067 other-1) сдвигается: стоять можно, полотна рядом нет, дальше 80 см не уходим", () => {
      const area = walkArea(apt(rect("a", 0, 0, 300, 400, [door])));
      const A = { ...area, bodyCm: BODY_CM };
      const bad = side(leaf(), 3);
      expect(nearOpenLeaf(area, bad.x, bad.y)).toBe(true);
      const ok = clearStartOfLeaves(A, bad, (x, y) => x > 0 && x < 300 && y > 0 && y < 400);
      expect(nearOpenLeaf(area, ok.x, ok.y)).toBe(false);
      expect(canStand(A, ok.x, ok.y)).toBe(true);
      expect(Math.hypot(ok.x - bad.x, ok.y - bad.y)).toBeLessThanOrEqual(80);
      expect(dist(area, ok)).toBeGreaterThanOrEqual(10);
    });

    it("контроль: точка вдали от полотна остаётся ровно той же", () => {
      const area = walkArea(apt(rect("a", 0, 0, 300, 400, [door])));
      const far = { x: 60, y: 60 };
      expect(nearOpenLeaf(area, far.x, far.y)).toBe(false);
      expect(clearStartOfLeaves({ ...area, bodyCm: BODY_CM }, far)).toBe(far);
    });

    it("крошечная комната без места для `canStand` (lastResort): стоять негде — не двигаем, ни в мебель, ни наружу", () => {
      const closet = rect("k", 0, 0, 105, 55, [{ kind: "door", edge: 0, offsetCm: 25, widthCm: 60 }]);
      const area = walkArea(apt(closet));
      const A = { ...area, bodyCm: BODY_CM, rooms: [], passages: [] };   // встать негде нигде: `canStand` всюду ложь
      const inside = (x: number, y: number): boolean => x > 0 && x < 105 && y > 0 && y < 55;
      const bad = { x: 20, y: 25 };
      expect(dist(area, bad)).toBeLessThan(10);
      expect(canStand(A, bad.x, bad.y)).toBe(false);
      const moved = clearStartOfLeaves(A, bad, inside);
      expect(moved).toEqual(bad);
    });

    // приёмка 64 (Codex): запасной поиск без canStand ставил камеру в мебель (комната 100×200, полотно по x=0, мебель x=10…100, старт (3,100) → (83,100))
    it("старт у полотна, а дальше только мебель: в мебель не сдвигаем — остаётся стоячая точка (отодвинуться можно лишь в щели у стены)", () => {
      const room = rect("m", 0, 0, 100, 200, []);
      const base = walkArea(alone(room), 0, [{ x: 55, y: 100, w: 90, d: 200, rot: 0, h: 80 }], 0);
      const area = { ...base, openLeaves: [[[0, 0], [0, 200]]] as [Pt2, Pt2][] };
      const start = { x: 3, y: 100 };
      expect(canStand(area, start.x, start.y)).toBe(true);
      expect(nearOpenLeaf(area, start.x, start.y)).toBe(true);
      expect(canStand(area, 83, 100)).toBe(false);                                        // то, куда прежний запасной поиск ставил камеру
      const out = clearStartOfLeaves(area, start, (x, y) => x > 0 && x < 100 && y > 0 && y < 200);
      expect(out.x).toBeLessThan(10);                                                      // в щели до мебели, не в мебели
      expect(canStand(area, out.x, out.y)).toBe(true);
    });

    it("контроль: мебель убрана — тот же старт уходит от полотна на стоячую точку", () => {
      const room = rect("m", 0, 0, 100, 200, []);
      const base = walkArea(alone(room), 0, [], 0);
      const area = { ...base, openLeaves: [[[0, 40], [0, 160]]] as [Pt2, Pt2][] };
      const out = clearStartOfLeaves(area, { x: 3, y: 100 }, (x, y) => x > 0 && x < 100 && y > 0 && y < 200);
      expect(nearOpenLeaf(area, out.x, out.y)).toBe(false);
      expect(canStand(area, out.x, out.y)).toBe(true);
    });

    // приёмка 65 Б: комната целиком под (высокой) мебелью — камера в мебель не встаёт ни в одном пути; выбор комнаты при этом работает (остальные тесты прогулки)
    describe("комната 100×200 целиком под мебелью", () => {
      const door2 = { kind: "door", edge: 2, offsetCm: 20, widthCm: 60 };
      const room = rect("m", 0, 0, 100, 200, [door2]);
      const nb = rect("nb", 110, 0, 100, 200, []);
      const wardrobe = { x: 50, y: 100, wCm: 100, dCm: 200, rot: 0, hCm: 200 };        // шкаф во весь пол: высокое — преграда (низкое глаз перешагивает: санузел)
      const area = walkArea(apt(room, nb), 28, [{ x: 50, y: 100, w: 100, d: 200, rot: 0, h: 200 }]);
      const A = { ...area, bodyCm: BODY_CM };
      const poly = room.poly as [number, number][];

      it("стоять негде нигде; запасные пути вьюера (nearestStandable) ничего не находят — вьюер кончает на `if (!best) return`", () => {
        for (let x = 1; x < 100; x += 3) for (let y = 1; y < 200; y += 3) expect(canStand(A, x, y)).toBe(false);
        expect(nearestStandable(A, 50, 100, 8, 6)).toBeNull();
        expect(nearestStandable(A, 30, 170, 8, 6)).toBeNull();
      });

      it("startFrame (обычная и тесная комната, вплоть до lastResort) не отдаёт точки в мебели: null", () => {
        for (const tight of [false, true]) {
          const f = startFrame({ poly, openings: [door2] as never, items: [wardrobe] as never, canStand: (x, y) => canStand(A, x, y), tight });
          expect(f).toBeNull();
        }
      });

      it("контроль: тот же шкаф вполовину пола — старт есть и стоячий", () => {
        const half = walkArea(apt(room, nb), 28, [{ x: 50, y: 150, w: 100, d: 100, rot: 0, h: 200 }]);
        const H = { ...half, bodyCm: BODY_CM };
        const f = startFrame({ poly, openings: [door2] as never, items: [{ ...wardrobe, y: 150, dCm: 100 }] as never, canStand: (x, y) => canStand(H, x, y) });
        expect(f).not.toBeNull();
        expect(canStand(H, f!.x, f!.y)).toBe(true);
      });

      it("вьюер: заключительный контроль стоит ПОСЛЕ `if (!best) return;` — пустой старт до него не доходит", () => {
        const src = readFileSync("lib/viewer3d/viewer.ts", "utf8");
        const iRet = src.indexOf("if (!best) return;\n    // ЗАКЛЮЧИТЕЛЬНЫЙ КОНТРОЛЬ"), iClr = src.indexOf("clearStartOfLeaves({");
        expect(iRet).toBeGreaterThan(0);
        expect(iClr).toBeGreaterThan(iRet);
      });
    });

    it("вьюер применяет контроль после ВСЕХ путей выбора: сразу перед постановкой камеры", () => {
      const src = readFileSync("lib/viewer3d/viewer.ts", "utf8");
      const tail = src.slice(src.indexOf("if (!best) return;\n    // ЗАКЛЮЧИТЕЛЬНЫЙ КОНТРОЛЬ"));
      expect(tail.length).toBeLessThan(src.length);
      expect(tail.indexOf("clearStartOfLeaves(")).toBeGreaterThan(0);
      expect(tail.indexOf("clearStartOfLeaves(")).toBeLessThan(tail.indexOf("this.pos.set(best.x, best.y)"));
    });
  });
});
