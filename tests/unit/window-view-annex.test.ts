// T-try-okno-p1 (владелец TG 2317/2322: «окно пристройки не видно»). Вид за главным окном комнаты («плоскость вида» и «кайма»,
// `openings.ts`) стоит за стеной на 30…31 см и тянется вдоль неё на метры. Если за этой стеной стоит другая коробка той же комнаты
// (пристройка-закуток тура «Этажи», `annexes`), картинка встаёт ВНУТРИ неё и закрывает окно в её стене (задание h0wE: «Комната 3»,
// ядро 520×330, закуток a1 285×165 за северной стеной с окном 140 см). Правило: вид за окном не заходит внутрь любой коробки комнаты
// (ядро + пристройки без балконов); без таких коробок — как было.
import * as THREE from "three";
import { describe, expect, it } from "vitest";

import { room as roomSchema, type Room } from "@/contracts/apartment";
import type { Material } from "@/contracts/configurator";
import { createMaterialCtx } from "@/lib/viewer3d/materials";
import { buildRoom } from "@/lib/viewer3d/rooms";

const MAT = { id: "x", titleRu: "", titleEn: "", colorHex: "#cccccc", roughness: 0.8, metalness: 0, tileCm: [100, 100], surfaces: [] } as unknown as Material;
const H = 270;

type Ann = { x: number; y: number; w: number; d: number; openings: unknown[] };

/** Ядро 520×330 с окном 150 см на северной стене (x 315…465) и пристройкой (по умолчанию — как a1 задания h0wE). */
function build(annexes: Ann[]): THREE.Group {
  const r: Room = roomSchema.parse({
    id: "living", kind: "living", titleRu: "Комната 3", titleEn: "Room 3", x: 0, y: 0, w: 520, d: 330, heightCm: H,
    openings: [{ kind: "window", wall: "north", offsetCm: 315, widthCm: 150, sillCm: 85, heightCm: 150 }],
    annexes,
  });
  const { group } = buildRoom(createMaterialCtx(1, false), r, MAT, MAT);
  group.updateMatrixWorld(true);
  return group;
}

// закуток a1: за северной стеной ядра, x 0…285, y 330…495; стык с ядром — junction на юге, своё окно 140 см на севере
const A1: Ann = {
  x: 0, y: 330, w: 285, d: 165,
  openings: [
    { kind: "opening", wall: "south", offsetCm: 0, widthCm: 285, junction: true },
    { kind: "window", wall: "north", offsetCm: 73.8, widthCm: 140, sillCm: 85, heightCm: 150 },
  ],
};
// тот же закуток, но за ЮЖНОЙ стеной ядра (окно ядра — на севере, их разделяет вся комната)
const A_SOUTH: Ann = {
  x: 0, y: -165, w: 285, d: 165,
  openings: [
    { kind: "opening", wall: "north", offsetCm: 0, widthCm: 285, junction: true },
    { kind: "window", wall: "south", offsetCm: 73.8, widthCm: 140, sillCm: 85, heightCm: 150 },
  ],
};

const views = (g: THREE.Group, room: string, side: string): THREE.Mesh[] => {
  const out: THREE.Mesh[] = [];
  g.getObjectByName(`joinery:${room}:${side}`)?.traverse((o) => { if (o.name.startsWith("window-view")) out.push(o as THREE.Mesh); });
  return out;
};
const bbox = (m: THREE.Mesh): THREE.Box3 => new THREE.Box3().setFromObject(m);
/** Внутренность коробки (план, см → сцена, м), сужена на 1 см со всех сторон: касание стены не считается заходом. */
const inner = (x: number, y: number, w: number, d: number): THREE.Box3 =>
  new THREE.Box3(new THREE.Vector3((x + 1) / 100, 0, (y + 1) / 100), new THREE.Vector3((x + w - 1) / 100, H / 100, (y + d - 1) / 100));
const widthM = (m: THREE.Mesh): number => { const b = bbox(m); return b.max.x - b.min.x; };

describe("вид за окном не заходит в коробки комнаты (пристройка-закуток за стеной с окном)", () => {
  it("основной случай (как h0wE): ни плоскость вида, ни кайма главного окна не пересекают внутренность закутка", () => {
    const g = build([A1]);
    const main = views(g, "living", "north");
    expect(main.length).toBeGreaterThan(0);
    const room = inner(0, 330, 285, 165);
    for (const m of main) expect(bbox(m).intersectsBox(room), `${m.name} @ ${JSON.stringify(bbox(m))}`).toBe(false);
    // кайма не пропала целиком: за пределами закутка (x > 286 см) она по-прежнему закрывает вид под углом
    const skirts = main.filter((m) => m.name === "window-view:skirt");
    expect(skirts.length).toBeGreaterThan(0);
    expect(Math.max(...skirts.map((m) => bbox(m).max.x))).toBeGreaterThan(10);
    // окно самого закутка, его вид и рама на месте
    expect(g.getObjectByName("joinery:living~0:north")).toBeDefined();
    expect(views(g, "living~0", "north").length).toBeGreaterThan(0);
  });

  it("−контроль 1: без пристройки кайма полной ширины — одним куском (>20 м), плоскость вида целая", () => {
    const g = build([]);
    const main = views(g, "living", "north");
    expect(main.filter((m) => m.name === "window-view")).toHaveLength(1);
    const skirts = main.filter((m) => m.name === "window-view:skirt");
    expect(skirts).toHaveLength(1);
    expect(widthM(skirts[0]!)).toBeGreaterThan(21);
  });

  it("−контроль 2: закуток у другой (южной) стены — кайма окна на севере не урезана", () => {
    const g = build([A_SOUTH]);
    const main = views(g, "living", "north");
    const skirts = main.filter((m) => m.name === "window-view:skirt");
    expect(skirts).toHaveLength(1);
    expect(widthM(skirts[0]!)).toBeGreaterThan(21);
    expect(main.filter((m) => m.name === "window-view")).toHaveLength(1);
  });

  it("балкон (`outdoor`) — прежнее правило не тронуто: за балконом вида нет вовсе", () => {
    const balcony: Ann & { outdoor: boolean } = { x: 0, y: 330, w: 285, d: 165, openings: [], outdoor: true };
    const g = build([balcony]);
    // за северной стеной ядра в 0…285 — балкон: прежнее правило (`touchesOutdoor`) гасит вид у стены целиком; кайма/плоскость не строятся
    expect(views(g, "living", "north")).toHaveLength(0);
  });
});
