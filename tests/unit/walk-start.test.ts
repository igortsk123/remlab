import { describe, expect, it } from "vitest";

import { insidePoly, type Pt } from "@/lib/viewer3d/poly-geometry";
import { hitsWindow, startFrame, VIEW_RAYS_DEG, wallDist, wallHit, type StartFrame, type StartInput } from "@/lib/viewer3d/walk-start";

// СТАРТ «ПРОГУЛКИ» (T-20261209-a2-noch, лист e053): внутри контура, стена не во весь кадр, вид на мебель, не в окно.
const rect = (w: number, d: number): Pt[] => [[0, 0], [w, 0], [w, d], [0, d]];
const heading = (f: StartFrame): number => (Math.atan2(f.target.x - f.x, f.target.y - f.y) * 180) / Math.PI;
const nearest = (poly: readonly Pt[], f: StartFrame): number => Math.min(...VIEW_RAYS_DEG.map((d) => wallHit(poly, f.x, f.y, heading(f) + d)!.dist));
const free = (): boolean => true;
const sofa = { x: 250, y: 560, wCm: 200, dCm: 90, rot: 180 };

function frame(input: Partial<StartInput> & { poly: readonly Pt[] }): StartFrame {
  const f = startFrame({ openings: [], items: [], canStand: free, ...input });
  expect(f).not.toBeNull();
  return f!;
}

describe("старт прогулки в комнате с контуром", () => {
  it("гостиная с диваном: внутри, отступ 0,6 м, стена дальше 1 м, диван в кадре", () => {
    const poly = rect(500, 650);
    const f = frame({ poly, items: [sofa] });
    expect(insidePoly(poly, f.x, f.y)).toBe(true);
    expect(wallDist(poly, f.x, f.y)).toBeGreaterThanOrEqual(60);
    expect(nearest(poly, f)).toBeGreaterThanOrEqual(100);
    const toSofa = (Math.atan2(sofa.x - f.x, sofa.y - f.y) * 180) / Math.PI;
    expect(Math.abs(((toSofa - heading(f) + 540) % 360) - 180)).toBeLessThan(30);
  });
  it("Г-образная прихожая (середина охвата — за стеной): старт внутри и не в стену", () => {
    const poly: Pt[] = [[0, 0], [860, 0], [860, 180], [200, 180], [200, 835], [0, 835]];
    const f = frame({ poly });
    expect(insidePoly(poly, f.x, f.y)).toBe(true);
    expect(wallDist(poly, f.x, f.y)).toBeGreaterThanOrEqual(60);
    expect(nearest(poly, f)).toBeGreaterThanOrEqual(100);
  });
  it("окно напротив двери: середина кадра не в окно", () => {
    const poly = rect(400, 500);
    const openings = [{ kind: "window", edge: 2, offsetCm: 100, widthCm: 200 }, { kind: "door", edge: 0, offsetCm: 150, widthCm: 90 }];
    const f = frame({ poly, openings, items: [{ x: 60, y: 250, wCm: 200, dCm: 90, rot: 90 }] });
    expect(hitsWindow(wallHit(poly, f.x, f.y, heading(f)), openings)).toBe(false);
  });
  it("тесный санузел 1,7×2 м: всё равно внутри, взгляд вдоль длинной стороны", () => {
    const poly = rect(170, 200);
    const f = frame({ poly });
    expect(insidePoly(poly, f.x, f.y)).toBe(true);
    expect(wallDist(poly, f.x, f.y)).toBeGreaterThanOrEqual(30);
    expect(nearest(poly, f)).toBeGreaterThanOrEqual(100);
  });
  it("щель уже 60 см — null (останется прежний выбор вьюера)", () => {
    expect(startFrame({ poly: rect(50, 300), openings: [], items: [], canStand: () => false })).toBeNull();
  });
});

describe("тесная комната под сантехникой", () => {
  const poly: [number, number][] = [[0, 0], [170, 0], [170, 200], [0, 200]];
  const low = [{ x: 85, y: 100, wCm: 170, dCm: 200, rot: 0, hCm: 85 }];

  it("весь пол занят низким — камера всё равно внутри комнаты, не в проёме", () => {
    const st = startFrame({ poly, openings: [], items: low, canStand: () => false });
    expect(st).not.toBeNull();
    expect(wallDist(poly, st!.x, st!.y)).toBeGreaterThanOrEqual(30);
  });

  it("весь пол занят высоким — стоять негде, прежний выбор", () => {
    expect(startFrame({ poly, openings: [], items: [{ ...low[0]!, hCm: 200 }], canStand: () => false })).toBeNull();
  });
});
