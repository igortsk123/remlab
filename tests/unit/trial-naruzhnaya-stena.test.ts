import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// «Наружная» стена (владелец TG 7895/7896): внутренняя стена прихожая/гостиная при «Удалить» получила «за ней улица», хотя по ту сторону — гостиная,
// только её ребро косое (не совпало с линией стены). Наружная = за стеной нет ни одной комнаты/площадки квартиры. Код — из блока `TRED PURE` страницы.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const NAMES = ["TRED", "trWallFrom", "trWallPiece", "trSlantPiece", "trBehindWall"];
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const L = new Function("window", `${head}\n;return {${NAMES.map((n) => `${n}: typeof ${n}==='undefined'?undefined:${n}`).join(",")}};`)({}) as Record<string, any>;

type Pt = [number, number];
const poly = (id: string, c: Pt[]) => {
  const xs = c.map((p) => p[0]), ys = c.map((p) => p[1]), x = Math.min(...xs), y = Math.min(...ys);
  return { id, bbox: { x, y, w: Math.max(...xs) - x, d: Math.max(...ys) - y }, contour: c };
};
const near = 45, tol = 12;
// прихожая: стена x = 277 от y = 619 до 904; гостиная — ребро у стены идёт косо (вверху отступает на 25 см: щель шире `tol`, угол ≈ 5°)
const HALL = poly("hall", [[14, 619], [277, 619], [277, 904], [14, 904]]);
const LIVING_SLANT = poly("living", [[302, 619], [621, 619], [621, 1218], [277, 1218], [277, 904]]);
const LIVING_STRAIGHT = poly("living", [[277, 619], [621, 619], [621, 1218], [277, 1218]]);
const LIVING_GAP = poly("living", [[300, 619], [621, 619], [621, 1218], [300, 1218]]);   // прямая стена, но с толстой щелью (> tol) до соседа
const edge = { a: [277, 619] as Pt, u: [0, 1] as Pt, L: 285 };

describe("наружная стена: за ней нет ни одной комнаты", () => {
  it("внутренняя стена, у соседа ребро косое — НЕ наружная (раньше: rooms=[hall], exterior=true)", () => {
    const pc = L.trWallPiece([HALL, LIVING_SLANT], [], edge, [277, 760], near, tol);
    expect(pc.axis).toBe("x"); expect(pc.rooms).toEqual(["hall"]);
    expect(pc.exterior).toBe(false);
  });
  it("внутренняя стена с щелью толще допуска до соседней комнаты — не наружная", () => {
    expect(L.trWallPiece([HALL, LIVING_GAP], [], edge, [277, 760], near, tol).exterior).toBe(false);
  });
  it("общая прямая стена — как была: две комнаты, не наружная", () => {
    const pc = L.trWallPiece([HALL, LIVING_STRAIGHT], [], edge, [277, 760], near, tol);
    expect(pc.rooms.sort()).toEqual(["hall", "living"]); expect(pc.exterior).toBe(false);
  });
  it("настоящая наружная стена (по ту сторону никого) остаётся наружной, и прямая и косая", () => {
    expect(L.trWallPiece([HALL], [], edge, [277, 760], near, tol).exterior).toBe(true);
    expect(L.trWallPiece([HALL, poly("far", [[400, 619], [621, 619], [621, 1218], [400, 1218]])], [], edge, [277, 760], near, tol).exterior).toBe(true);   // сосед дальше 40 см — улица/двор
    const V = poly("v", [[0, 0], [200, 0], [300, 100], [300, 300], [0, 300]]), S = Math.SQRT1_2;
    expect(L.trWallPiece([V], [], { a: [200, 0] as Pt, u: [S, S] as Pt, L: Math.hypot(100, 100) }, [250, 50], near, tol).exterior).toBe(true);
  });
  it("косая внутренняя стена, у соседа ребро почти по ней, но чуть вне допуска — тоже не наружная", () => {
    const A = poly("a", [[0, 0], [200, 0], [300, 100], [300, 300], [0, 300]]), B = poly("b", [[200, 0], [400, 0], [400, 100], [300, 112], [210, 5]]);
    const pc = L.trWallPiece([A, B], [], { a: [200, 0] as Pt, u: [Math.SQRT1_2, Math.SQRT1_2] as Pt, L: Math.hypot(100, 100) }, [250, 50], near, tol);
    expect(pc.slant).toBe(true); expect(pc.exterior).toBe(false);
  });
  it("площадка (балкон/лоджия) за стеной — это комната: стена не наружная", () => {
    const BAL = poly("balkon", [[277, 619], [400, 619], [400, 904], [277, 904]]);
    expect(L.trWallPiece([HALL, BAL], [], edge, [277, 760], near, tol).exterior).toBe(false);
  });
});
