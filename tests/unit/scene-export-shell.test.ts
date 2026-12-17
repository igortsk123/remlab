import { readFileSync, writeFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

import { room as roomSchema } from "@/contracts/apartment";
import { insidePoly, signedArea, type Pt } from "@/lib/viewer3d/poly-geometry";
import { SHELL_THICK_CM, shellOf } from "@/lib/viewer3d/scene-export-shell";

// ФОТО ПО КНОПКЕ — ПО КОНТУРУ (T-20261217-z68-foto-kontur, владелец TG 7427): оболочка для Blender берётся из тех же рамок стен и кусков вокруг проёмов,
// что строят просмотрщик, а не из прямоугольника W×D. Г-образная комната 500×400 с вырезом 200×200 в правом верхнем углу.
const FIXTURE = "tests/fixtures/shell-l-room.json";
const L: Pt[] = [[0, 0], [500, 0], [500, 200], [300, 200], [300, 400], [0, 400]];
const room = (x: number, y: number, polyOpenings: unknown[] = []) => roomSchema.parse({
  id: "r", kind: "hall", titleRu: "Прихожая", titleEn: "Hall", x, y, w: 300, d: 400, heightCm: 270, openings: [],
  poly: L.map(([px, py]) => [px + x, py + y]), polyOpenings,
});
const door = (edge: number, offsetCm: number) => ({ kind: "door", wall: "south", edge, offsetCm, widthCm: 90 });

describe("оболочка комнаты по контуру для рендера", () => {
  it("комната без контура — оболочки нет (рендер строит прежнюю коробку)", () => {
    expect(shellOf(roomSchema.parse({ id: "r", kind: "hall", titleRu: "П", titleEn: "H", x: 0, y: 0, w: 300, d: 400, openings: [] }))).toBeUndefined();
  });

  it("контур переведён в координаты от угла комнаты, ребро на ребро", () => {
    const s = shellOf(room(1000, 2000))!;
    expect(s.poly).toEqual(L);
    expect(s.walls).toHaveLength(L.length);
    expect(s.outer).toHaveLength(L.length);
    expect(signedArea(s.poly)).toBeGreaterThan(0);
  });

  it("у Г-образной комнаты есть вогнутый угол: площадь контура меньше охвата, центр охвата — в вырезе, снаружи", () => {
    const s = shellOf(room(0, 0))!;
    expect(signedArea(s.poly)).toBeCloseTo(500 * 400 - 200 * 200, 3);
    expect(insidePoly(s.poly, 400, 300)).toBe(false);
  });

  it("стены сшиты: конец одной = начало следующей, тыл плиты — тот же угол, что у соседа", () => {
    const s = shellOf(room(0, 0))!;
    s.walls.forEach((w, i) => {
      const n = s.walls[(i + 1) % s.walls.length]!;
      expect(w.ox + w.dx * w.lengthCm).toBeCloseTo(n.ox, 6);
      expect(w.oy + w.dy * w.lengthCm).toBeCloseTo(n.oy, 6);
      expect(w.backEnd[0]).toBeCloseTo(n.backStart[0], 6);
      expect(w.backEnd[1]).toBeCloseTo(n.backStart[1], 6);
    });
  });

  it("плита уходит наружу: тыл каждой стены — вне контура, на толщину от лица (у прямых углов и в вогнутом)", () => {
    const s = shellOf(room(0, 0))!;
    for (const w of s.walls) {
      expect(insidePoly(s.poly, w.backStart[0], w.backStart[1])).toBe(false);
      expect(insidePoly(s.poly, w.backEnd[0], w.backEnd[1])).toBe(false);
    }
    // ребро юга: лицо на 1 см внутрь, тыл — на толщину наружу от линии контура
    expect(s.thicknessCm).toBe(SHELL_THICK_CM);
    expect(s.walls[0]!.backStart[1]).toBeCloseTo(-SHELL_THICK_CM, 6);
    expect(s.outer[0]).toEqual(s.walls[0]!.backStart);
  });

  it("проём на ребре выреза стены в нужном месте: дверь на ребре 3 (внутренняя сторона выреза) — кусок стены разрезан, вырез — в cuts", () => {
    const s = shellOf(room(0, 0, [door(3, 50)]))!;
    const w = s.walls[3]!;
    expect(w.cuts).toHaveLength(1);
    expect(w.cuts[0]!.kind).toBe("door");
    expect(w.cuts[0]!.u1 - w.cuts[0]!.u0).toBeCloseTo(90, 6);
    // над дверью — перемычка, слева и справа — стена: три куска, ни один не перекрывает вырез у пола
    expect(w.rects.length).toBe(3);
    const floorRects = w.rects.filter((r) => r.v0 === 0);
    expect(floorRects.every((r) => r.u1 <= w.cuts[0]!.u0 + 1e-6 || r.u0 >= w.cuts[0]!.u1 - 1e-6)).toBe(true);
    // стены без проёмов — цельные
    expect(s.walls[0]!.rects).toEqual([{ u0: 0, u1: s.walls[0]!.lengthCm, v0: 0, v1: 270 }]);
  });

  it("золотой образец: Python-сторона (`cycles_probe/test_shell_geom.py`) строит грани по этому же файлу", () => {
    const got = shellOf(room(0, 0, [door(3, 50)]));
    if (process.env.UPDATE_SHELL_FIXTURE === "1") writeFileSync(FIXTURE, JSON.stringify({ heightCm: 270, shell: got }, null, 1) + "\n");
    expect(JSON.parse(JSON.stringify({ heightCm: 270, shell: got }))).toEqual(JSON.parse(readFileSync(FIXTURE, "utf8")));
  });

  it("сдвиг комнаты по квартире не меняет оболочку (всё от угла комнаты)", () => {
    expect(shellOf(room(1234, 567, [door(3, 50)]))).toEqual(shellOf(room(0, 0, [door(3, 50)])));
  });
});
