import * as THREE from "three";
import { describe, expect, it } from "vitest";

import { room as roomSchema } from "@/contracts/apartment";
import type { Material } from "@/contracts/configurator";
import { createMaterialCtx } from "@/lib/viewer3d/materials";
import { edgeFrames, insidePoly, signedArea, type Pt } from "@/lib/viewer3d/poly-geometry";
import { buildRoom } from "@/lib/viewer3d/rooms";
import { walkRoomAt } from "@/lib/viewer3d/walk";
import { geoExtent } from "@/lib/configurator/demo-rooms";
import { polyOpenings } from "@/lib/configurator/fromDemo";

// КОСЫЕ СТЕНЫ В 3D (А2, план try-kosye-steny-3d-01): пол, потолок и стены строятся по контуру `room.poly`, проёмы стоят на рёбрах,
// в углах нет щелей, старый JSON без `poly` проходит схему и строится прежней коробкой.

const MAT = { id: "x", titleRu: "", titleEn: "", colorHex: "#cccccc", roughness: 0.8, metalness: 0, tileCm: [100, 100], surfaces: [] } as unknown as Material;
// пятиугольник против часовой: юг, восток, север, КОСОЕ ребро 3 (юго-запад → северо-запад), запад; ядро 250×300 у востока
const POLY: Pt[] = [[0, 0], [400, 0], [400, 300], [150, 300], [0, 150]];
const base = { id: "r", kind: "living", titleRu: "Г", titleEn: "L", x: 150, y: 0, w: 250, d: 300 };
const polyRoom = (polyOpenings: unknown[] = [], poly: Pt[] = POLY) => roomSchema.parse({ ...base, openings: [], poly, polyOpenings });
const winOn = (edge: number, offsetCm: number, widthCm = 100) => ({ kind: "window", wall: "north", edge, offsetCm, widthCm, sillCm: 85, heightCm: 150 });
const build = (r: ReturnType<typeof polyRoom>) => { const v = buildRoom(createMaterialCtx(1, false), r, MAT, MAT); v.group.updateMatrixWorld(true); return v; };

describe("контракт комнаты с косыми стенами", () => {
  it("контур против часовой с проёмами на рёбрах — принимается", () => {
    expect(polyRoom([winOn(3, 40)]).poly).toHaveLength(5);
  });
  it("старый JSON без poly проходит схему как прежде (поля не появляются)", () => {
    const r = roomSchema.parse({ ...base, openings: [{ kind: "window", wall: "south", offsetCm: 20, widthCm: 100 }] });
    expect(r.poly).toBeUndefined();
    expect(r.polyOpenings).toBeUndefined();
  });
  it("контур по часовой стрелке — отказ", () => {
    expect(() => polyRoom([], [...POLY].reverse())).toThrow();
  });
  it("проём с номером ребра за пределами контура — отказ", () => {
    expect(() => polyRoom([winOn(9, 10)])).toThrow();
  });
  it("проём на ребре без номера ребра — отказ", () => {
    expect(() => polyRoom([{ ...winOn(3, 10), edge: undefined }])).toThrow();
  });
});

describe("рамки стен по рёбрам", () => {
  const fr = edgeFrames(POLY, 1);
  it("площадь контура положительна, рамок столько же, сколько рёбер", () => {
    expect(signedArea(POLY)).toBeGreaterThan(0);
    expect(fr).toHaveLength(POLY.length);
  });
  it("конец каждой стены совпадает с началом следующей — в углу нет щели (клина неба)", () => {
    fr.forEach((f, i) => {
      const n = fr[(i + 1) % fr.length]!;
      expect(f!.ox + f!.dx * f!.lengthCm).toBeCloseTo(n!.ox, 6);
      expect(f!.oy + f!.dy * f!.lengthCm).toBeCloseTo(n!.oy, 6);
    });
  });
  it("лицо стены смотрит внутрь контура, в том числе у косого ребра", () => {
    for (const f of fr) {
      const nx = Math.sin(f!.rotY), nz = Math.cos(f!.rotY);          // локальная +Z стены в плоскости плана (x, y)
      const mx = f!.ox + f!.dx * f!.lengthCm / 2, my = f!.oy + f!.dy * f!.lengthCm / 2;
      expect(insidePoly(POLY, mx + nx * 10, my + nz * 10)).toBe(true);
      expect(insidePoly(POLY, mx - nx * 10, my - nz * 10)).toBe(false);
    }
  });
  it("прямые рёбра остаются осевыми: вдвинуты ровно на 1 см", () => {
    expect(fr[0]!.oy).toBeCloseTo(1, 6);       // юг
    expect(fr[1]!.ox).toBeCloseTo(399, 6);     // восток
  });
});

describe("сборка комнаты по контуру", () => {
  it("пол — по контуру: площадь равна площади контура, лицом вверх; потолок — лицом вниз", () => {
    const { group, floor, floors } = build(polyRoom());
    expect(floors).toEqual([floor]);
    const area = (m: THREE.Object3D, dir: 1 | -1) => {
      const g = (m as THREE.Mesh).geometry, p = g.getAttribute("position");
      let s = 0, ny = 0;
      for (let i = 0; i < p.count; i += 3) {
        const a = new THREE.Vector3().fromBufferAttribute(p, i), b = new THREE.Vector3().fromBufferAttribute(p, i + 1), c = new THREE.Vector3().fromBufferAttribute(p, i + 2);
        const n = b.sub(a).cross(c.sub(a));
        s += n.length() / 2; ny += n.y * dir;
      }
      return { s, up: ny > 0 };
    };
    const f = area(floor, 1), c = area(group.children.find((x) => x.name === "ceiling:r")!, -1);
    expect(f.s).toBeCloseTo(signedArea(POLY) / 10000, 4);
    expect(f.up).toBe(true);
    expect(c.s).toBeCloseTo(f.s, 4);
    expect(c.up).toBe(true);                                         // dir −1: нормаль потолка смотрит вниз
  });

  it("у каждого ребра есть своя стена, стена косого ребра стоит на нём", () => {
    const { group } = build(polyRoom());
    for (let i = 0; i < POLY.length; i++) expect(group.children.some((c) => c.name === `wall:r:edge${i}`)).toBe(true);
    const [a, b] = [POLY[3]!, POLY[4]!];
    for (const m of group.children.filter((c) => c.name === "wall:r:edge3")) {
      const x = m.position.x * 100, z = m.position.z * 100;
      // расстояние до прямой косого ребра — ровно вдвинутые 1 см
      const d = Math.abs((b[0] - a[0]) * (a[1] - z) - (a[0] - x) * (b[1] - a[1])) / Math.hypot(b[0] - a[0], b[1] - a[1]);
      expect(d).toBeCloseTo(1, 1);
    }
  });

  it("окно на косом ребре: столярка на этом ребре и стена разрезана вокруг проёма", () => {
    const plain = build(polyRoom());
    const { group } = build(polyRoom([winOn(3, 60, 120)]));
    expect(group.children.some((c) => c.name === "joinery:r:edge3")).toBe(true);
    const parts = (g: THREE.Group) => g.children.filter((c) => c.name === "wall:r:edge3").length;
    expect(parts(group)).toBeGreaterThan(parts(plain.group));        // слева, справа, над и под окном
    expect(group.children.some((c) => c.name === "joinery:r:edge1")).toBe(false);
  });

  it("проём у самого угла: куски стены не выходят за стену и не оставляют щель до соседней", () => {
    const f3 = edgeFrames(POLY, 1)[3]!;
    const { group } = build(polyRoom([winOn(3, 1, 80)]));
    const lens = group.children.filter((c) => c.name === "wall:r:edge3").map((m) => {
      const g = (m as THREE.Mesh).geometry as THREE.PlaneGeometry;
      return g.parameters.width * 100;
    });
    expect(Math.max(0, ...lens)).toBeLessThanOrEqual(f3.lengthCm + 1e-6);
  });

  it("прямая комната без poly строится прежней коробкой: стены по сторонам света, пол — плоскость", () => {
    const r = roomSchema.parse({ ...base, openings: [] });
    const { group, floor } = build(r as never);
    expect(group.children.some((c) => c.name === "wall:r:south")).toBe(true);
    expect(group.children.some((c) => /edge\d/.test(c.name))).toBe(false);
    expect((floor.geometry as THREE.PlaneGeometry).parameters.width).toBeCloseTo(2.5, 6);
  });
});

describe("вид из окна у вогнутой вершины (живой тур Воронежа, спальня 30.11)", () => {
  // спальня zcxFcAAe: вершина (205,−5) вогнутая — продолжение ребра с окном уходит внутрь комнаты
  const BED: Pt[] = [[-225, 121], [55, -145], [205, -5], [340, 0], [363, 350], [0, 345]];
  const bed = roomSchema.parse({ ...base, x: 0, y: 0, w: 340, d: 345, openings: [], poly: BED, polyOpenings: [winOn(1, 45, 130)] });
  it("плоскость вида и кайма не стоят внутри контура комнаты", () => {
    const v = build(bed);
    const views: THREE.Object3D[] = [];
    v.group.traverse((o) => { if (o.name.startsWith("window-view")) views.push(o); });
    expect(views.length).toBeGreaterThan(0);
    for (const m of views) {
      const b = new THREE.Box3().setFromObject(m);
      // плоскость стоит вертикально: её след на плане — отрезок между двумя углами охвата по диагонали, проверяем точки вдоль него через 2 см
      const g = (m as THREE.Mesh).geometry as THREE.PlaneGeometry;
      const half = (g.parameters.width * 100) / 2;
      const c = new THREE.Vector3(); b.getCenter(c);
      const ax = new THREE.Vector3(1, 0, 0).applyQuaternion(m.getWorldQuaternion(new THREE.Quaternion()));
      for (let t = -half; t <= half; t += 2) {
        expect(insidePoly(BED, c.x * 100 + ax.x * t, c.z * 100 + ax.z * t)).toBe(false);
      }
    }
  });
  it("прямая комната: окно как прежде — плоскость вида есть", () => {
    const v = build(polyRoom([winOn(0, 100, 150)]));
    let n = 0;
    v.group.traverse((o) => { if (o.name === "window-view") n += 1; });
    expect(n).toBe(1);
  });
});

describe("ходьба и раскладка комнат с контуром", () => {
  const r = polyRoom();
  it("косая часть — пол прогулки: точка у скоса внутри контура, за скосом — нет", () => {
    expect(walkRoomAt({ rooms: [r] } as never, 100, 200)).toBe("r");
    expect(walkRoomAt({ rooms: [r] } as never, 50, 280)).toBeNull();
  });
  it("охват комнаты — по контуру (выходит за ядро в минус)", () => {
    expect(geoExtent({ w: 250, d: 300, poly: [[-150, 0], [250, 0], [250, 300], [0, 300], [-150, 150]] })).toEqual({ x0: -150, x1: 250, y0: 0, y1: 300 });
    expect(geoExtent({ w: 250, d: 300 })).toEqual({ x0: 0, x1: 250, y0: 0, y1: 300 });   // прямая — как прежде
  });
  it("проёмы витрины на рёбрах: номер ребра и смещение переносятся, чужие номера отбрасываются", () => {
    const ops = polyOpenings({ w: 250, d: 300, poly: POLY, poly_openings: [
      { kind: "window", edge: 3, offset_cm: 40, width_cm: 120, sill_cm: 85, height_cm: 150 },
      { kind: "door", edge: 7, offset_cm: 10, width_cm: 90 },
      { kind: "door", offset_cm: 10, width_cm: 90 },
    ] } as never);
    expect(ops).toHaveLength(1);
    expect(ops[0]).toMatchObject({ kind: "window", edge: 3, offsetCm: 40, widthCm: 120, sillCm: 85, heightCm: 150 });
  });
});
