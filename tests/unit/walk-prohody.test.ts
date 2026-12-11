// «Прогулка» тура: из комнаты в комнату только через проём контура (T-20261210-a4-prohody, владелец TG 4505).
import { describe, expect, it } from "vitest";

import type { Apartment, Room } from "@/contracts/apartment";
import { walkKey } from "@/lib/viewer3d/flat-scene";
import { setDoorLeafDeg, walkDoorLeafDeg } from "@/lib/viewer3d/opening-ir";
import { leafSegments } from "@/lib/viewer3d/walk-start";
import { canStand, walkArea } from "@/lib/viewer3d/walk";
import { planRoute } from "@/lib/viewer3d/walk-motion";

const rect = (id: string, x: number, y: number, w: number, d: number, polyOpenings: object[]): Room =>
  ({ id, kind: "living", titleRu: id, titleEn: id, x, y, w, d, heightCm: 270, openings: [],
    poly: [[x, y], [x + w, y], [x + w, y + d], [x, y + d]], polyOpenings }) as unknown as Room;
// две комнаты за стеной 25 см; дверь — на правой стене левой комнаты (ребро 1), у соседа на этом месте проём без створки (ребро 3, отсчёт
// снизу вверх: y 150…230) — так двери по общей стене хранит сборка тура (`plan-joints.ts:reconcilePlanDoors`)
const door = { kind: "door", edge: 1, offsetCm: 150, widthCm: 80 };
const back = { kind: "opening", edge: 3, offsetCm: 170, widthCm: 80 };
const flat = (openings: object[], other: object[] = [back]): Apartment => ({ rooms: [rect("a", 0, 0, 300, 400, openings), rect("b", 325, 0, 300, 400, other)] }) as unknown as Apartment;
const from = { x: 150, y: 190 };
const to = { x: 475, y: 190 };

describe("проходы по проёмам контура", () => {
  it("через проём — доходим, толщина стены не помеха", () => {
    const area = walkArea(flat([door]));
    for (let x = 150; x <= 475; x += 5) expect(canStand(area, x, 190), `x=${x}`).toBe(true);
    expect(planRoute(area, from, to)?.at(-1)).toEqual(to);
  });

  it("сквозь стену рядом с проёмом нельзя", () => {
    const area = walkArea(flat([door]));
    expect(canStand(area, 312, 60)).toBe(false);
    expect(canStand(area, 312, 300)).toBe(false);
  });

  it("проёма нет, окно или входная — стена остаётся стеной", () => {
    for (const openings of [[], [{ ...door, kind: "window" }], [{ ...door, isEntrance: true }]]) {
      expect(canStand(walkArea(flat(openings, [])), 312, 190)).toBe(false);
    }
  });

  // приёмка Codex 10.12: у соседа на этом месте глухая стена (проёма нет или он в стороне) — сквозь неё не пройти
  it("без встречного проёма у соседа прохода нет — ни с какой стороны", () => {
    for (const other of [[], [{ ...back, kind: "window" }], [{ ...back, offsetCm: 20 }], [{ ...back, edge: 1 }]]) {
      const area = walkArea(flat([door], other));
      for (let x = 275; x <= 350; x += 5) for (let y = 150; y <= 230; y += 5) {
        if (x > 272 && x < 353) expect(canStand(area, x, y), `x=${x} y=${y}`).toBe(false);
      }
    }
  });

  // приёмка Codex 10.12: сосед начинается ниже верхнего края двери — точка (345,160) вне обеих комнат
  it("проход не выходит за комнаты и общую часть проёмов", () => {
    const rooms = [rect("a", 0, 0, 300, 400, [door]), rect("b", 325, 180, 300, 220, [{ kind: "opening", edge: 3, offsetCm: 170, widthCm: 50 }])];
    const area = walkArea({ rooms } as unknown as Apartment);
    expect(canStand(area, 345, 160)).toBe(false);
    expect(canStand(area, 312, 160)).toBe(false); // стена выше нижней комнаты
    expect(canStand(area, 312, 205)).toBe(true);
    for (let x = 200; x <= 420; x += 2) for (let y = 100; y <= 300; y += 2) {
      if (!canStand(area, x, y)) continue;
      const inA = x < 300, inB = x > 325 && y > 180, inHole = x >= 297 && x <= 328 && y >= 180 && y <= 230;
      expect(inA || inB || inHole, `x=${x} y=${y}`).toBe(true);
    }
  });

  it("закрытая коробка дыры плана (fill-N) — не комната: в ней не встать", () => {
    const area = walkArea({ rooms: [rect("a", 0, 0, 300, 400, []), rect("fill-1", 320, 0, 70, 400, [])] } as unknown as Apartment);
    expect(canStand(area, 355, 200)).toBe(false);
  });

  it("между стенами третья комната — проём не сквозной", () => {
    const rooms = [rect("a", 0, 0, 300, 400, [door]), rect("b", 380, 0, 300, 400, [back]), rect("c", 310, 0, 60, 400, [])];
    const area = walkArea({ rooms } as unknown as Apartment);
    expect(canStand(area, 305, 190)).toBe(false);
    expect(canStand(area, 375, 190)).toBe(false);
  });

  // приёмка Codex 10.12 (vetki-47): запасные прямоугольные проходы — только для комнат БЕЗ контура; появление такой комнаты в
  // квартире не открывает путь сквозь глухую стену между комнатами с контуром
  describe("смешанная квартира: часть комнат без контура", () => {
    // у комнат с контуром есть и коробочный проём (как у данных тура): на восточной стене a, y 150…230 — но у b встречного проёма нет
    const boxDoor = { kind: "door", wall: "east", offsetCm: 150, widthCm: 80 };
    const withBox = (r: Room, openings: object[]): Room => ({ ...r, openings }) as unknown as Room;
    const noPoly = (id: string, x: number, y: number, w: number, d: number, openings: object[]): Room =>
      ({ id, kind: "living", titleRu: id, titleEn: id, x, y, w, d, heightCm: 270, openings }) as unknown as Room;
    const wall = (area: ReturnType<typeof walkArea>): boolean[] => {
      const out: boolean[] = [];
      for (let x = 275; x <= 335; x += 5) for (let y = 150; y <= 230; y += 5) out.push(canStand(area, x, y));
      return out;
    };
    const a = (): Room => withBox(rect("a", 0, 0, 300, 400, [{ ...door }]), [boxDoor]);
    const b = (): Room => withBox(rect("b", 310, 0, 300, 400, []), []);

    it("без третьей комнаты глухая стена b — стена", () => {
      expect(wall(walkArea({ rooms: [a(), b()] } as unknown as Apartment)).some(Boolean)).toBe(false);
    });

    it("третья комната без контура вдали — глухая стена по-прежнему стена", () => {
      const far = noPoly("far", 1000, 0, 200, 200, []);
      expect(wall(walkArea({ rooms: [a(), b(), far] } as unknown as Apartment)).some(Boolean)).toBe(false);
    });

    it("запасной проход остаётся для самих комнат без контура: дверь между двумя коробками", () => {
      const p = noPoly("p", 0, 1000, 300, 400, [{ kind: "door", wall: "east", offsetCm: 150, widthCm: 80 }]);
      const q = noPoly("q", 310, 1000, 300, 400, []);
      const area = walkArea({ rooms: [a(), b(), p, q] } as unknown as Apartment);
      expect(canStand(area, 305, 1190)).toBe(true);
      expect(wall(area).some(Boolean)).toBe(false);
    });
  });

  // приёмка проходов, советник 10.12 (P1): при 30° полотно перекрывало середину проёма, и камера на каждом переходе шла сквозь створку.
  // В «Прогулке» двери открыты широко (`walkDoorLeafDeg`), створка с T-20261211-stvorka — тонкая преграда (tests/unit/walk-stvorka.test.ts), путь через проём обязан её обойти.
  describe("путь через проём не пересекает створку", () => {
    const cross = (p: [number, number], q: [number, number], a: { x: number; y: number }, b: { x: number; y: number }): boolean => {
      const o = (u: { x: number; y: number }, v: { x: number; y: number }, w: { x: number; y: number }): number => (v.x - u.x) * (w.y - u.y) - (v.y - u.y) * (w.x - u.x);
      const P = { x: p[0], y: p[1] }, Q = { x: q[0], y: q[1] };
      return o(P, Q, a) * o(P, Q, b) < 0 && o(a, b, P) * o(a, b, Q) < 0;
    };
    const hits = (hinge: string | undefined, deg: number, route: { x: number; y: number }[]): number => {
      const poly: [number, number][] = [[0, 0], [300, 0], [300, 400], [0, 400]];
      const leaves = leafSegments(poly, [{ kind: "door", edge: 1, offsetCm: 150, widthCm: 80, ...(hinge ? { hinge } : {}) }], deg);
      let n = 0;
      for (let i = 1; i < route.length; i++) for (const [p, q] of leaves) if (cross([route[i - 1]!.x, route[i - 1]!.y], [route[i]!.x, route[i]!.y], { x: p[0], y: p[1] }, { x: q[0], y: q[1] })) n += 1;
      return n;
    };
    const routes = (door: object): { x: number; y: number }[][] => {
      const area = walkArea(flat([door]));
      return [from, { x: 150, y: 160 }, { x: 150, y: 225 }].flatMap((f) => [to, { x: 560, y: 160 }, { x: 560, y: 225 }].map((t) => [f, ...(planRoute(area, f, t) ?? [])]));
    };

    it("в прогулке (99°) ни один путь из комнаты в комнату не режет створку — обе петли", () => {
      for (const hinge of [undefined, "right"]) {
        for (const r of routes({ ...door, ...(hinge ? { hinge } : {}) })) {
          expect(r.length).toBeGreaterThan(1);
          expect(hits(hinge, walkDoorLeafDeg(), r), `hinge=${hinge} ${JSON.stringify(r)}`).toBe(0);
        }
      }
    });

    it("при 30° (вид сверху, план) тот же путь створку режет — тест не пустой", () => {
      expect(hits(undefined, 30, routes(door)[0]!)).toBe(1);
      expect(hits("right", 30, routes({ ...door, hinge: "right" })[0]!)).toBe(1);
    });

    it("страница этажей просит 30°, прогулка всё равно открывает двери широко", () => {
      setDoorLeafDeg(30);
      try {
        expect(walkDoorLeafDeg()).toBeGreaterThanOrEqual(90);
        expect(hits(undefined, walkDoorLeafDeg(), routes(door)[0]!)).toBe(0);
      } finally { setDoorLeafDeg(null); }
    });
  });

  it("дверь наружу (за ней нет комнаты) прохода не даёт", () => {
    const area = walkArea(flat([{ ...door, edge: 3 }]));
    expect(canStand(area, -10, 200)).toBe(false);
  });

  it("мебель у двери не запирает комнату: запас 12 см, а не 30", () => {
    const chest = { x: 360, y: 285, w: 60, d: 100, rot: 0 };
    const area = walkArea(flat([door]), 28, [chest]);
    expect(planRoute(area, from, { x: 560, y: 190 })?.at(-1)).toEqual({ x: 560, y: 190 });
  });

  it("в крошечной кладовке есть где встать", () => {
    const area = walkArea({ rooms: [rect("closet", 0, 0, 105, 54, [])] } as unknown as Apartment);
    expect(canStand(area, 52, 27)).toBe(true);
  });
});

describe("клавиши прогулки", () => {
  const key = (code: string, extra: object = {}): string | null =>
    walkKey({ code, altKey: false, ctrlKey: false, metaKey: false, target: null, ...extra } as unknown as KeyboardEvent);

  it("стрелки и WASD — наши; с Ctrl и в поле ввода — нет", () => {
    expect(["ArrowUp", "ArrowLeft", "KeyW", "KeyD", "ShiftLeft"].map((c) => key(c))).toEqual(["ArrowUp", "ArrowLeft", "KeyW", "KeyD", "ShiftLeft"]);
    expect(key("Escape")).toBeNull();
    expect(key("ArrowLeft", { ctrlKey: true })).toBeNull();
    expect(key("ArrowLeft", { target: { tagName: "INPUT" } })).toBeNull();
  });
});
