import * as THREE from "three";
import { describe, expect, it } from "vitest";

import { room as roomSchema, type Room } from "@/contracts/apartment";
import type { Material } from "@/contracts/configurator";
import { createMaterialCtx } from "@/lib/viewer3d/materials";
import { buildRoom, contoursBesides } from "@/lib/viewer3d/rooms";

// ВИД ЗА ОКНОМ НЕ ЗАХОДИТ В СОСЕДНЮЮ КОМНАТУ (T-20261209-a2-noch, лист e053): окно на общей или близкой стене ставило кайму (≈21 м) поперёк соседней
// гостиной — камера «Прогулки» видела двор вместо комнаты. Правило одно для прямых и косых стен: режем по контурам всех остальных комнат квартиры.
const MAT = { id: "m", kind: "paint", colorHex: "#cccccc", titleRu: "м", titleEn: "m", tileCm: 100 } as unknown as Material;
const H = 270;
type Pt = [number, number];
const rect = (x: number, y: number, w: number, d: number): Pt[] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];

// спальня x 0…350, y 230…925, окно на дальней по y стене (y = 925); гостиная справа x 350…890, y 445…1320 — тянется дальше линии этого окна
const bedroom = (poly: boolean): Room => roomSchema.parse({
  id: "bedroom", kind: "bedroom", titleRu: "Спальня", titleEn: "Bedroom", x: 0, y: 230, w: 350, d: 695, heightCm: H,
  openings: poly ? [] : [{ kind: "window", wall: "north", offsetCm: 195, widthCm: 150, sillCm: 85, heightCm: 150 }],
  ...(poly ? { poly: rect(0, 230, 350, 695), polyOpenings: [{ kind: "window", wall: "north", edge: 2, offsetCm: 195, widthCm: 150, sillCm: 85, heightCm: 150 }] } : {}),
});
const living: Room = roomSchema.parse({
  id: "living", kind: "living", titleRu: "Гостиная", titleEn: "Living", x: 350, y: 445, w: 540, d: 875, heightCm: H, openings: [], poly: rect(350, 445, 540, 875),
});

function views(room: Room, others?: Pt[][]): THREE.Mesh[] {
  const { group } = buildRoom(createMaterialCtx(1, false), room, MAT, MAT, others ? { others } : {});
  group.updateMatrixWorld(true);
  const out: THREE.Mesh[] = [];
  group.traverse((o) => { if (o.name.startsWith("window-view")) out.push(o as THREE.Mesh); });
  return out;
}
/** Внутренность гостиной в сцене (м), сужена на 1 см: касание стены не считается заходом. */
const inLiving = new THREE.Box3(new THREE.Vector3(3.51, 0, 4.46), new THREE.Vector3(8.89, H / 100, 13.19));
const crossing = (m: THREE.Mesh[]): string[] => m.filter((o) => new THREE.Box3().setFromObject(o).intersectsBox(inLiving)).map((o) => o.name);

describe.each([["прямые стены", false], ["косые стены (контур)", true]] as const)("вид за окном и соседняя комната — %s", (_, poly) => {
  const room = bedroom(poly);
  it("отрицательный контроль: без соседей кайма идёт сквозь гостиную", () => {
    expect(crossing(views(room))).toContain("window-view:skirt");
  });
  it("с контурами квартиры ни плоскость вида, ни кайма в гостиную не заходят; свой вид за окном остаётся", () => {
    const m = views(room, contoursBesides([room, living], room.id));
    expect(crossing(m)).toEqual([]);
    expect(m.filter((o) => o.name === "window-view")).toHaveLength(1);
    expect(m.filter((o) => o.name === "window-view:skirt").length).toBeGreaterThan(0);
  });
});

describe("контуры остальных комнат", () => {
  it("себя не берёт; прямая комната — прямоугольником, пристройка и балкон — тоже", () => {
    const flat = roomSchema.parse({ id: "k", kind: "kitchen", titleRu: "Кухня", titleEn: "Kitchen", x: 100, y: 0, w: 200, d: 100, heightCm: H, openings: [],
      annexes: [{ x: 200, y: 0, w: 50, d: 100, openings: [], outdoor: true }] });
    expect(contoursBesides([living, flat], "living")).toEqual([rect(100, 0, 200, 100), rect(300, 0, 50, 100)]);
  });
});
