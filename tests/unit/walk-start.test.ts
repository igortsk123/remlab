import { describe, expect, it } from "vitest";

import { insidePoly, type Pt } from "@/lib/viewer3d/poly-geometry";
import { hitsWindow, startFrame, VIEW_RAYS_DEG, wallDist, wallHit, type StartFrame, type StartInput, doorwayFrame, isTightRoom, leafSegments, sightCm, frameSightCm } from "@/lib/viewer3d/walk-start";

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

describe("тесные санузел и кладовка: камера в дверном проёме (progulka-tesnye.json)", () => {
  const poly = rect(150, 200);
  const portal = { edge: 0, offsetCm: 40, widthCm: 70, kind: "opening" };
  const free = (x: number, y: number): boolean => wallDist(poly, x, y) >= 1;

  it("тесная — по виду или подписи и по площади из подписи", () => {
    expect(isTightRoom({ kind: "bathroom", titleRu: "Санузел 3.0 м²" })).toBe(true);
    expect(isTightRoom({ kind: "bathroom", titleRu: "Туалет 3.4 м²", poly: rect(260, 150) })).toBe(true); // по контуру 3,9 — решает подпись
    expect(isTightRoom({ kind: "bathroom", titleRu: "Ванная 6.6 м²" })).toBe(false);
    expect(isTightRoom({ kind: "living", titleRu: "Кладовая 1.0 м²" })).toBe(true);
    expect(isTightRoom({ kind: "living", titleRu: "Балкон 0.8 м²" })).toBe(false);
    expect(isTightRoom({ kind: "hall", titleRu: "Прихожая 2.0 м²" })).toBe(false);
    expect(isTightRoom({ kind: "bathroom", titleRu: "Санузел", poly })).toBe(true); // подписи площади нет — по контуру 3,0
  });

  it("граница порога: ровно 3,5 м² — тесная, 3,51 — уже нет (и по подписи, и по контуру)", () => {
    expect(isTightRoom({ kind: "bathroom", titleRu: "Санузел 3.5 м²" })).toBe(true);
    expect(isTightRoom({ kind: "bathroom", titleRu: "Санузел 3,5 м²" })).toBe(true);
    expect(isTightRoom({ kind: "bathroom", titleRu: "Санузел 3.51 м²" })).toBe(false);
    expect(isTightRoom({ kind: "bathroom", titleRu: "Санузел", poly: rect(350, 100) })).toBe(true); // 3,50 по контуру
    expect(isTightRoom({ kind: "bathroom", titleRu: "Санузел", poly: rect(351, 100) })).toBe(false); // 3,51 по контуру
    expect(isTightRoom({ kind: "living", titleRu: "Кладовая 3.5 м²" })).toBe(true);
    expect(isTightRoom({ kind: "living", titleRu: "Кладовая 3.51 м²" })).toBe(false);
  });

  it("выключатель: doorway=false — тесных нет", () => {
    expect(isTightRoom({ kind: "bathroom", titleRu: "Санузел 3.0 м²" }, { doorway: false, max_area_m2: 3.5, kinds: ["bathroom"], title_re: "кладов", min_view_cm: 60 })).toBe(false);
  });

  it("камера — в проёме, взгляд внутрь", () => {
    const f = startFrame({ poly, openings: [portal], items: [], canStand: free, tight: true })!;
    expect(f.x).toBeGreaterThanOrEqual(40);
    expect(f.x).toBeLessThanOrEqual(110);
    expect(f.y).toBeLessThanOrEqual(40);
    expect(f.target.y).toBeGreaterThan(f.y + 60);
    expect(sightCm(poly, [], f.x, f.y, heading(f))!).toBeGreaterThanOrEqual(100);
  });

  it("створка, открытая внутрь, не перекрывает взгляд", () => {
    const door = { edge: 0, offsetCm: 40, widthCm: 70, kind: "door", hinge: "left", swingCm: 70 };
    const leaves = leafSegments(poly, [door], 30);
    expect(leaves).toHaveLength(1);
    expect(leaves[0]![1][1]).toBeCloseTo(35, 0); // край створки — на 35 см в глубь комнаты
    const f = startFrame({ poly, openings: [door], items: [], canStand: free, tight: true, leafDeg: 30 })!;
    for (const d of VIEW_RAYS_DEG) expect(sightCm(poly, leaves, f.x, f.y, heading(f) + d)!).toBeGreaterThanOrEqual(60);
  });

  it("створка наружу, входная и проём без двери — не преграда", () => {
    const base = { edge: 0, offsetCm: 40, widthCm: 70 };
    expect(leafSegments(poly, [{ ...base, kind: "door", swingCm: 0 }, { ...base, kind: "door", swingCm: 70, isEntrance: true }, { ...base, kind: "opening" }], 30)).toHaveLength(0);
  });

  it("кладовка глубиной 55 см: внутри встать некуда — камера на пороге, а не снаружи", () => {
    const closet = rect(105, 55);
    const input = { poly: closet, openings: [{ edge: 0, offsetCm: 25, widthCm: 60, kind: "opening" }], items: [], canStand: (x: number, y: number) => wallDist(closet, x, y) >= 28 };
    const f = startFrame({ ...input, tight: true })!;
    expect(f.y).toBeGreaterThan(0);
    expect(f.y).toBeLessThanOrEqual(5);
    expect(f.target.y).toBeGreaterThan(f.y + 30);
    expect(startFrame(input)).toBeNull(); // не тесная — как было
  });

  it("от двери ближе, чем из прежней точки, — остаётся прежняя", () => {
    const long = rect(320, 110);
    const input = { poly: long, openings: [{ edge: 0, offsetCm: 115, widthCm: 70, kind: "opening" }], items: [], canStand: (x: number, y: number) => wallDist(long, x, y) >= 28 };
    const kept = startFrame(input)!;
    expect(startFrame({ ...input, tight: true })).toEqual(kept);
    expect(frameSightCm(input, kept)).toBeGreaterThan(frameSightCm(input, doorwayFrame(input)!));
  });

  it("из проёма дальше полуметра не видно — null, остаётся прежний выбор", () => {
    const slot = rect(90, 45);
    expect(doorwayFrame({ poly: slot, openings: [{ ...portal, offsetCm: 10 }], items: [], canStand: (x, y) => wallDist(slot, x, y) >= 1 })).toBeNull();
  });
});

// Приёмка Codex 10.12: запасной выбор (встать негде) не ставит камеру ни в высокий предмет, ни за контур комнаты
describe("запасной выбор камеры тесной комнаты", () => {
  const ell: Pt[] = [[0, 0], [150, 0], [150, 40], [40, 40], [40, 150], [0, 150]];
  const nowhere = (): boolean => false;

  it("комната целиком под шкафом — камеры в шкафу нет, с проёмом и без", () => {
    const small = rect(100, 55);
    const items = [{ x: 50, y: 27.5, wCm: 100, dCm: 55, rot: 0, hCm: 240 }];
    for (const openings of [[], [{ edge: 0, offsetCm: 20, widthCm: 60, kind: "opening" }]]) {
      expect(startFrame({ poly: small, openings, items, canStand: nowhere, tight: true })).toBeNull();
    }
  });

  it("Г-образная без дверей: середина по площади снаружи — камера всё равно внутри", () => {
    const f = startFrame({ poly: ell, openings: [], items: [], canStand: nowhere, tight: true })!;
    expect(insidePoly(ell, f.x, f.y)).toBe(true);
  });

  it("Г-образная со шкафом в углу: внутри контура и не в шкафу", () => {
    const items = [{ x: 20, y: 20, wCm: 40, dCm: 40, rot: 0, hCm: 240 }];
    const f = startFrame({ poly: ell, openings: [], items, canStand: nowhere, tight: true })!;
    expect(insidePoly(ell, f.x, f.y)).toBe(true);
    expect(Math.hypot(Math.max(f.x - 40, 0), Math.max(f.y - 40, 0))).toBeGreaterThanOrEqual(5);
  });
});
