// «Прогулка» тура: из комнаты в комнату только через проём контура (T-20261210-a4-prohody, владелец TG 4505).
import { describe, expect, it } from "vitest";

import type { Apartment, Room } from "@/contracts/apartment";
import { walkKey } from "@/lib/viewer3d/flat-scene";
import { canStand, walkArea } from "@/lib/viewer3d/walk";
import { planRoute } from "@/lib/viewer3d/walk-motion";

const rect = (id: string, x: number, y: number, w: number, d: number, polyOpenings: object[]): Room =>
  ({ id, kind: "living", titleRu: id, titleEn: id, x, y, w, d, heightCm: 270, openings: [],
    poly: [[x, y], [x + w, y], [x + w, y + d], [x, y + d]], polyOpenings }) as unknown as Room;
// две комнаты за стеной 25 см; дверь — на правой стене левой комнаты (ребро 1), у соседа своего проёма нет
const door = { kind: "door", edge: 1, offsetCm: 150, widthCm: 80 };
const flat = (openings: object[]): Apartment => ({ rooms: [rect("a", 0, 0, 300, 400, openings), rect("b", 325, 0, 300, 400, [])] }) as unknown as Apartment;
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
      expect(canStand(walkArea(flat(openings)), 312, 190)).toBe(false);
    }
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
