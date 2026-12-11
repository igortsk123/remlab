// «Прогулка» тура: открытая створка двери — тонкая преграда для шага и пути «иди сюда» (T-20261211-stvorka; находка Codex, ход 58).
// Угол и сторону створки берём там же, где их берёт показ 3D: `walkDoorLeafDeg` (угол в прогулке) и `leafSegments` (петли, сторона).
import { describe, expect, it } from "vitest";

import type { Apartment, Room } from "@/contracts/apartment";
import { walkDoorLeafDeg } from "@/lib/viewer3d/opening-ir";
import { canStand, nearOpenLeaf, walkArea } from "@/lib/viewer3d/walk";
import { followRoute, newRoute, planRoute, slideStep, type Pt } from "@/lib/viewer3d/walk-motion";
import { leafSegments } from "@/lib/viewer3d/walk-start";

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
        const route = planRoute(area, from, { x: 480, y: 200 });
        expect(route, `из (${from.x},${from.y})`).not.toBeNull();
      }
    });

    it("мебель не отрезает закуток — полотно остаётся преградой", () => {
      const small = { x: 40, y: 40, w: 60, d: 60, rot: 0, h: 60 };
      expect(walkArea(flat(), 28, [small]).leaves).toHaveLength(1);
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
});
