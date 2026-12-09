import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { fromDemoVariant, type DemoContext, type DemoData } from "@/lib/configurator/fromDemo";
import { ROOM_GAP_CM, roomsPosFromPanels } from "@/lib/configurator/demo-rooms";

// ВИДЫ ВСЕЙ КВАРТИРЫ (T-20261209-04 п.9): комнаты тура встают на свои места плана (`rooms_pos`), а не лесенкой.
const live = JSON.parse(readFileSync("tests/fixtures/flat-bridge-live-0511.json", "utf8")) as DemoData;
const gold = JSON.parse(readFileSync("tests/fixtures/flat-bridge-live-0511.golden.json", "utf8")) as { contexts: Record<string, DemoContext> };
const RU = gold.contexts.flat215!;
const set16 = live.variants!.find((v) => v.id === "set16")!;
const bed = { ...structuredClone(set16), id: "bed1", room_id: "bedroom-1" };
const hall = { ...structuredClone(set16), id: "hall1", room_id: "hall-1" };
const withRooms: DemoData = { ...live, variants: [...live.variants!, bed, hall] };
const livingW = live.room!.w!;

const at = (data: DemoData) => fromDemoVariant(data, "set16", RU)!.apartment.rooms.map((r) => [r.id, r.x, r.y]);

describe("комнаты по плану", () => {
  it("без плана — лесенкой, как раньше", () => {
    const a = at(withRooms);
    expect(a[0]).toEqual(["living", 0, 0]);
    expect(a[1]![1]).toBe(livingW + ROOM_GAP_CM);
  });

  it("с планом — каждая комната на своём месте, стык в стык", () => {
    const pos = { living: { x: 369, y: 8 }, "bedroom-1": { x: 8, y: 287 }, "hall-1": { x: 154, y: 8 } };
    expect(at({ ...withRooms, rooms_pos: pos })).toEqual([["living", 369, 8], ["bedroom-1", 8, 287], ["hall-1", 154, 8]]);
  });

  it("комната другого этажа плана в квартиру не входит", () => {
    const pos = { living: { x: 0, y: 0 }, "hall-1": { x: 500, y: 0 } };
    expect(at({ ...withRooms, rooms_pos: pos }).map((r) => r[0])).toEqual(["living", "hall-1"]);
  });

  it("пустая комната (нечего ставить) по плану есть, лесенкой — нет", () => {
    const bath = { ...structuredClone(set16), id: "bath1", room_id: "bathroom-1", items: [], decor: [] };
    const data: DemoData = { ...live, variants: [...live.variants!, bath] };
    expect(at(data).map((r) => r[0])).toEqual(["living"]);
    expect(at({ ...data, rooms_pos: { living: { x: 0, y: 0 }, "bathroom-1": { x: 400, y: 0 } } }).map((r) => r[0])).toEqual(["living", "bathroom-1"]);
  });

  it("комната открытого варианта остаётся, даже если плана для неё нет", () => {
    const pos = { "hall-1": { x: 0, y: 0 }, "bedroom-1": { x: 100, y: 0 } };
    expect(at({ ...withRooms, rooms_pos: pos }).map((r) => r[0])).toContain("living");
  });
});

describe("roomsPosFromPanels", () => {
  const panels = [
    { rooms: [{ id: "a", bbox: { x: 8, y: 8 } }, { id: "b", bbox: { x: 300, y: 8 } }] },
    { rooms: [{ id: "c", bbox: { x: 0, y: 0 } }, { id: "d", bbox: { x: 100, y: 0 } }] },
  ];
  it("берёт лист, где открытая комната", () => {
    expect(roomsPosFromPanels(panels, "d")).toEqual({ c: { x: 0, y: 0 }, d: { x: 100, y: 0 } });
  });
  it("нет такой комнаты — первый лист", () => {
    expect(Object.keys(roomsPosFromPanels(panels, "zzz")!)).toEqual(["a", "b"]);
  });
  it("меньше двух комнат с местом — плана нет", () => {
    expect(roomsPosFromPanels([{ rooms: [{ id: "a", bbox: { x: 1, y: 1 } }] }], "a")).toBeNull();
    expect(roomsPosFromPanels(undefined)).toBeNull();
    expect(roomsPosFromPanels([{ rooms: [{ id: "a" }, { id: "b" }] }])).toBeNull();
  });
});
