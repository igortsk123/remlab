import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Стены плана тура — как в векторе (T-20261207-10, владелец 07.12 TG 3960). Исполняем настоящий блок TRWALL из страницы.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const block = html.slice(html.indexOf("// TRWALL START"), html.indexOf("// TRWALL END"));
type Plan = { full: string[]; low: { pts: number[][]; window: boolean }[] } | null;
const trWallPlan = new Function(`${block}\nreturn trWallPlan;`)() as (panels: unknown, tf: unknown) => Plan;

const rect = (x0: number, y0: number, x1: number, y1: number): number[][] => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
// стена 400 см толщиной 36 с разрывом под окно 100…200 и под дверь 250…340; под окном — подоконная часть
const walls = [
  { z0: 0, z1: 260, polys: [{ outer: rect(0, 0, 100, 36), holes: [] }, { outer: rect(200, 0, 250, 36), holes: [] }, { outer: rect(340, 0, 400, 36), holes: [] }] },
  { z0: 0, z1: 90, polys: [{ outer: rect(100, 0, 200, 36), holes: [] }] },
  { z0: 210, z1: 260, polys: [{ outer: rect(100, 0, 200, 36), holes: [] }] },
];
const openings = [{ kind: "window", c: [150, 18], widthCm: 100 }, { kind: "door", c: [295, 18], widthCm: 90 }];
const panel = { id: "p0", walls, openings };
const tf = [{ id: "p0", ox: 0, top: 0, x0: 0, y0: 0 }];

describe("тур: стены из вектора", () => {
  it("толщина и прямизна — из данных: см листа → метры без подмены", () => {
    const w = trWallPlan([panel], tf)!;
    expect(w.full).toEqual(["M0 0L1 0L1 0.36L0 0.36Z", "M2 0L2.5 0L2.5 0.36L2 0.36Z", "M3.4 0L4 0L4 0.36L3.4 0.36Z"]);
    expect(w.low).toEqual([{ pts: [[1, 0], [2, 0], [2, 0.36], [1, 0.36]], window: true }]);
  });
  it("нижняя полоса без окна — ограждение, не окно", () => {
    const w = trWallPlan([{ ...panel, openings: [openings[1]] }], tf)!;
    expect(w.low.map((l) => l.window)).toEqual([false]);
  });
  it("прежняя схема (null): нет стен; окна и двери правили; проём не сходится со стенами", () => {
    expect(trWallPlan([{ ...panel, walls: [] }], tf)).toBeNull();
    expect(trWallPlan([{ ...panel, openings: [{ ...openings[0], key: "s0" }] }], tf)).toBeNull();
    expect(trWallPlan([{ ...panel, openings: [{ kind: "door", c: [50, 18], widthCm: 90 }] }], tf)).toBeNull();     // дверь внутри стены
    expect(trWallPlan([{ ...panel, openings: [{ kind: "window", c: [295, 18], widthCm: 90 }] }], tf)).toBeNull();  // окно без подоконной части
    expect(trWallPlan([panel], [])).toBeNull();
  });
});
