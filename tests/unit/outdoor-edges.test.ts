// Z82 (владелец TG 8013/8020): балкон/лоджия рисуется по рёбрам контура — стена дома / ограждение / стекло; над остеклённым — плита; открытый — без потолка.
// Чистые части (`outdoor-edges.ts`), мост бандла (`fromDemo.polyEdges`) и сборка комнаты (`rooms.ts:buildPolyRoom`).
import { describe, expect, it } from "vitest";
import * as THREE from "three";

import { room as roomSchema, type Room } from "@/contracts/apartment";
import type { Material } from "@/contracts/configurator";
import { polyEdges } from "@/lib/configurator/fromDemo";
import { createMaterialCtx } from "@/lib/viewer3d/materials";
import { glassEdge, GLASS_FROM_CM, hasRoof, isOpenwork, parapetOf, railEdgeBoxes, RAIL_NORM_CM } from "@/lib/viewer3d/outdoor-edges";
import { buildRoom } from "@/lib/viewer3d/rooms";

const MAT = { id: "x", titleRu: "", titleEn: "", colorHex: "#cccccc", roughness: 0.8, metalness: 0, tileCm: [100, 100], surfaces: [] } as unknown as Material;
const names = (g: THREE.Object3D): string[] => { const out: string[] = []; g.traverse((o) => { if (o.name) out.push(o.name); }); return out; };

// балкон 200 × 100: ребро 0 — юг (к дому), 1 — восток, 2 — север (фасад), 3 — запад
const POLY: [number, number][] = [[0, 0], [200, 0], [200, 100], [0, 100]];
const balcony = (polyEdgesIn?: Room["polyEdges"]): Room => roomSchema.parse({
  id: "outdoor-1", kind: "hall", titleRu: "Балкон", titleEn: "Balcony", x: 0, y: 0, w: 200, d: 100, heightCm: 260, openings: [], poly: POLY, polyOpenings: [],
  ...(polyEdgesIn ? { polyEdges: polyEdgesIn } : {}),
});
const build = (r: Room) => buildRoom(createMaterialCtx(1, false), r, MAT, MAT, { ceiling: true, lamp: true }).group;

describe("outdoor-edges: чистые части", () => {
  it("ограждение — высота как дали, поручень сверху, стойки на концах, прутья между", () => {
    const b = railEdgeBoxes(240, 110);
    expect(Math.max(...b.map((x) => x.z + x.sz / 2))).toBeLessThanOrEqual(110 + 1e-6);
    expect(b.filter((x) => x.sz === 110).map((x) => x.u)).toEqual(expect.arrayContaining([0, 240]));
    expect(b.filter((x) => x.su === 2).length).toBe(19);        // шаг прутьев 12 см: 240/12 − 1
    expect(railEdgeBoxes(0)).toEqual([]);
    expect(Math.max(...railEdgeBoxes(100).map((x) => x.z + x.sz / 2))).toBeCloseTo(RAIL_NORM_CM, 5);   // высоты нет — по норме 1,2 м
  });
  it("стекло — от парапета до потолка, стойки через ~0,9 м, рама по краям", () => {
    const { pane, frame } = glassEdge(270, 100, 260);
    expect(pane).not.toBeNull();
    expect(pane!.z - pane!.sz / 2).toBeGreaterThanOrEqual(100);
    expect(pane!.z + pane!.sz / 2).toBeLessThanOrEqual(260);
    expect(frame.filter((x) => x.sz > 100).length).toBe(Math.round(270 / 90) + 1);
    expect(glassEdge(0, 100, 260).pane).toBeNull();
    expect(glassEdge(100, 260, 260).pane).toBeNull();
  });
  it("плита — только над остеклённым; схема рёбер — только если хоть одно ребро не стена", () => {
    expect(hasRoof([{ kind: "wall" }, { kind: "rail" }])).toBe(false);
    expect(hasRoof([{ kind: "wall" }, { kind: "glass" }])).toBe(true);
    expect(hasRoof(undefined)).toBe(false);
    expect(isOpenwork(undefined)).toBe(false);
    expect(isOpenwork([{ kind: "wall" }, { kind: "wall" }])).toBe(false);
    expect(isOpenwork([{ kind: "wall" }, { kind: "rail" }])).toBe(true);
    expect(parapetOf({ kind: "glass" })).toBe(GLASS_FROM_CM);
    expect(parapetOf({ kind: "glass", hCm: 120 })).toBe(120);
  });
});

describe("мост бандла: poly_edges → polyEdges", () => {
  const geo = { w: 200, d: 100, title: "Балкон", openings: [], poly: POLY };
  it("по записи на ребро; число не сошлось или вид неизвестен — поля нет", () => {
    const ok = [{ kind: "wall" }, { kind: "rail", hCm: 120 }, { kind: "glass", hCm: 100 }, { kind: "rail" }];
    expect(polyEdges({ ...geo, poly_edges: ok })).toEqual([{ kind: "wall" }, { kind: "rail", hCm: 120 }, { kind: "glass", hCm: 100 }, { kind: "rail" }]);
    expect(polyEdges({ ...geo, poly_edges: ok.slice(0, 3) })).toBeUndefined();
    expect(polyEdges({ ...geo, poly_edges: [{ kind: "wall" }, { kind: "x" }, { kind: "wall" }, { kind: "wall" }] })).toBeUndefined();
    expect(polyEdges(geo)).toBeUndefined();
  });
  it("высота — в пределах 50–150 см; число — не число отбрасывается", () => {
    expect(polyEdges({ ...geo, poly_edges: [{ kind: "rail", hCm: 400 }, { kind: "rail", hCm: 5 }, { kind: "rail", hCm: Number.NaN }, { kind: "wall" }] }))
      .toEqual([{ kind: "rail", hCm: 150 }, { kind: "rail", hCm: 50 }, { kind: "rail" }, { kind: "wall" }]);
  });
  it("схема принимает polyEdges только по числу рёбер poly", () => {
    expect(() => balcony([{ kind: "wall" }])).toThrow();
  });
});

describe("сборка балкона по рёбрам", () => {
  const wallsOf = (g: THREE.Object3D) => names(g).filter((n) => n.startsWith("wall:outdoor-1:"));
  it("без схемы рёбер — как раньше: четыре стены, потолок, люстра", () => {
    const n = names(build(balcony()));
    expect(new Set(wallsOf(build(balcony())))).toEqual(new Set(["edge0", "edge1", "edge2", "edge3"].map((e) => `wall:outdoor-1:${e}`)));
    expect(n).toContain("ceiling:outdoor-1");
    expect(n).toContain("ceiling:outdoor-1:lamp");
    expect(n.some((x) => x.startsWith("openwork:"))).toBe(false);
  });
  it("открытый: стена дома + три ограждения, без потолка и люстры", () => {
    const g = build(balcony([{ kind: "wall" }, { kind: "rail", hCm: 120 }, { kind: "rail", hCm: 120 }, { kind: "rail", hCm: 120 }]));
    const n = names(g);
    expect(new Set(wallsOf(g))).toEqual(new Set(["wall:outdoor-1:edge0"]));
    expect(n.filter((x) => x.endsWith(":railing")).length).toBe(3);
    expect(n).not.toContain("ceiling:outdoor-1");
    expect(n).not.toContain("ceiling:outdoor-1:lamp");
  });
  it("остеклён перед: парапет и стекло только на фасаде, над ним плита, люстры нет", () => {
    const g = build(balcony([{ kind: "wall" }, { kind: "rail", hCm: 120 }, { kind: "glass", hCm: 100 }, { kind: "rail", hCm: 120 }]));
    const n = names(g);
    expect(n.filter((x) => x.endsWith(":glass"))).toEqual(["openwork:outdoor-1:edge2:glass"]);
    expect(new Set(wallsOf(g))).toEqual(new Set(["wall:outdoor-1:edge0", "wall:outdoor-1:edge2"]));   // дом и парапет под стеклом
    expect(n).toContain("ceiling:outdoor-1");
    expect(n).not.toContain("ceiling:outdoor-1:lamp");
  });
  it("парапет под стеклом — ровно заданной высоты, не в потолок", () => {
    const g = build(balcony([{ kind: "wall" }, { kind: "rail" }, { kind: "glass", hCm: 110 }, { kind: "rail" }]));
    let top = 0;
    g.traverse((o) => { if (o.name === "wall:outdoor-1:edge2") { const b = new THREE.Box3().setFromObject(o); top = Math.max(top, b.max.y); } });
    expect(top).toBeCloseTo(1.1, 2);
  });
});
