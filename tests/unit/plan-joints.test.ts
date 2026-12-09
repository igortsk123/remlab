// Стыки комнат по плану (T-20261209-04 п.9): общая дверь — одна створка, дыры плана — своя коробка.
import { describe, expect, it } from "vitest";
import type { Opening } from "@/contracts/apartment";
import { planFillFromPanels, reconcilePlanDoors, type JointRoom } from "@/lib/configurator/plan-joints";

const door = (wall: Opening["wall"], offsetCm: number, widthCm = 80, extra: Partial<Opening> = {}): Opening =>
  ({ kind: "door", wall, offsetCm, widthCm, swingCm: widthCm, ...extra });
const room = (id: string, x: number, y: number, w: number, d: number, openings: Opening[] = []): JointRoom => ({ id, x, y, w, d, openings });

describe("reconcilePlanDoors", () => {
  // гостиная 400×500 справа, прихожая 200×300 слева; общая стена x = 200 (восток прихожей = запад гостиной)
  const hall = (o: Opening[]) => room("hall", 0, 0, 200, 300, o);
  const living = (o: Opening[]) => room("living", 200, 0, 400, 500, o);

  it("общая дверь в обеих комнатах: створка у большей комнаты, у меньшей — проём без створки на том же месте", () => {
    const out = reconcilePlanDoors([hall([door("east", 73)]), living([door("west", 77)])]);
    const h = out[0]!.openings, l = out[1]!.openings;
    expect(l).toHaveLength(1);
    expect(l[0]!.kind).toBe("door");   // гостиная просторнее — дверь её
    expect(l[0]!.offsetCm).toBe(77);
    expect(h).toHaveLength(1);
    expect(h[0]).toMatchObject({ kind: "opening", wall: "east", offsetCm: 77, widthCm: 80 });
  });

  it("дверь без пары у соседа — у соседа появляется проём (створка не упирается в глухую стену)", () => {
    const out = reconcilePlanDoors([hall([door("east", 100)]), living([])]);
    expect(out[0]!.openings[0]!.kind).toBe("door");
    expect(out[1]!.openings).toHaveLength(1);
    expect(out[1]!.openings[0]).toMatchObject({ kind: "opening", wall: "west", offsetCm: 100, widthCm: 80 });
  });

  it("входная дверь остаётся дверью, даже если комната меньше", () => {
    const out = reconcilePlanDoors([hall([door("east", 70, 90, { isEntrance: true })]), living([door("west", 70, 90)])]);
    expect(out[0]!.openings[0]!.kind).toBe("door");
    expect(out[1]!.openings[0]!.kind).toBe("opening");
  });

  it("комнаты без общей стены не меняются; исходные данные не трогаются", () => {
    const a = room("a", 0, 0, 200, 200, [door("south", 40)]), b = room("b", 1000, 1000, 200, 200, [door("north", 40)]);
    const out = reconcilePlanDoors([a, b]);
    expect(out[0]!.openings).toEqual(a.openings);
    expect(out[1]!.openings).toEqual(b.openings);
    const c = hall([door("east", 73)]);
    reconcilePlanDoors([c, living([])]);
    expect(c.openings).toHaveLength(1);
    expect(c.openings[0]!.kind).toBe("door");
  });

  it("комнаты с контуром: отсчёт — вдоль ребра", () => {
    // две прямоугольные комнаты, заданные контуром; общее ребро x = 200 (у A — ребро 1 сверху вниз, у B — ребро 3 снизу вверх)
    const A: JointRoom = { id: "A", x: 0, y: 0, w: 200, d: 300, poly: [[0, 0], [200, 0], [200, 300], [0, 300]], openings: [],
      polyOpenings: [{ ...door("north", 50, 70), edge: 1 }] };
    const B: JointRoom = { id: "B", x: 200, y: 0, w: 100, d: 300, poly: [[200, 0], [300, 0], [300, 300], [200, 300]], openings: [], polyOpenings: [] };
    const out = reconcilePlanDoors([A, B]);
    expect(out[0]!.polyOpenings![0]!.kind).toBe("door");   // A просторнее
    const added = out[1]!.polyOpenings!;
    expect(added).toHaveLength(1);
    // ребро B 3: от (200,300) к (200,0) — отсчёт сверху вниз у A [50..120] превращается в [180..250] от начала ребра B
    expect(added[0]).toMatchObject({ kind: "opening", edge: 3 });
    expect(added[0]!.offsetCm).toBeCloseTo(180, 5);
    expect(added[0]!.widthCm).toBeCloseTo(70, 5);
  });
});

describe("planFillFromPanels", () => {
  const sq = (x0: number, y0: number, x1: number, y1: number): [number, number][] => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
  const panel = (...cs: [number, number][][]) => [{ rooms: cs.map((contour, i) => ({ id: `r${i}`, contour })) }];

  it("ниша внутри квартиры — дыра с контуром; внешняя пустота — нет", () => {
    // кольцо из четырёх комнат вокруг ниши 40×80
    const p = panel(sq(0, 0, 300, 100), sq(0, 100, 100, 300), sq(140, 100, 300, 180), sq(0, 180, 300, 300), sq(100, 100, 140, 180).slice(0, 0));
    const fills = planFillFromPanels(p as never, "r0");
    expect(fills).toHaveLength(1);
    const f = fills[0]!;
    expect(f.x).toBeCloseTo(100, 0);
    expect(f.y).toBeCloseTo(100, 0);
    expect(f.w).toBeCloseTo(40, 0);
    expect(f.d).toBeCloseTo(80, 0);
    expect(f.poly).toHaveLength(4);
  });

  it("щель тоньше порога и пустота снаружи не считаются", () => {
    const thin = panel(sq(0, 0, 200, 100), sq(0, 108, 200, 200), sq(-50, 0, 0, 200), sq(200, 0, 250, 200));
    expect(planFillFromPanels(thin as never, "r0")).toEqual([]);
    expect(planFillFromPanels(panel(sq(0, 0, 100, 100), sq(300, 0, 400, 100)) as never, "r0")).toEqual([]);
  });

  it("нет плана — пусто", () => {
    expect(planFillFromPanels(undefined)).toEqual([]);
    expect(planFillFromPanels(panel(sq(0, 0, 100, 100)) as never, "r0")).toEqual([]);
  });
});
