import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z81 (директор 21.12, лист z47-001 сотни): «конец стены потянули» на перегородке кухня/гостиная. Тянется южная стена кухни (отрезок x 10…374),
// две ошибки: (1) подпись площади = площадь контура со стенами (балкон 1,1 → 6,59), а не «подпись + изменение»; (2) ребро балкона (x 316…736) ехало
// целиком и заезжало в гостиную. Код — прямо из `flat215-demo/index.html` (блок `TRED PURE` и куски вокруг), комнаты — настоящие контуры листа.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const NAMES = ["TRED", "trWallFrom", "trWallOnly", "trWallMove", "trWallEndWall", "trContourArea", "trAreaMoved", "trAreaOf", "tredFit"];
const L = new Function("window", `${head}\n;return {${NAMES.map((n) => `${n}: typeof ${n}==='undefined'?undefined:${n}`).join(",")}};`)({}) as Record<string, any>;

type Pt = [number, number];
const R = (id: string, name: string, areaM2: number, contour: Pt[]) => {
  const xs = contour.map((p) => p[0]), ys = contour.map((p) => p[1]), x = Math.min(...xs), y = Math.min(...ys);
  return { id, name, areaM2, contour, bbox: { x, y, w: Math.max(...xs) - x, d: Math.max(...ys) - y } };
};
// z47-001 как есть (дамп страницы до правки): подпись листа — площадь без стен, меньше контура
const ROOMS = [
  R("hall-1", "Прихожая", 4.6, [[157, 10], [374, 10], [374, 298], [239, 298], [239, 214], [199, 214], [199, 113], [157, 113]]),
  R("living", "Гостиная", 19, [[374, 10], [736, 10], [736, 593], [374, 593]]),
  R("kitchen-1", "Кухня", 9.1, [[10, 323], [199, 323], [199, 298], [374, 298], [374, 593], [10, 593]]),
  R("bathroom-1", "Санузел", 3.5, [[10, 113], [199, 113], [199, 323], [10, 323]]),
  R("other-1", "Кладовая", 1.2, [[10, 10], [157, 10], [157, 113], [10, 113]]),
  R("outdoor-1", "Балкон", 1.1, [[316, 593], [736, 593], [736, 682], [316, 728]]),
];
const lim = { side_min_cm: L.TRED.side_min_cm, wall_gap_cm: L.TRED.wall_gap_cm, rect_tol: L.TRED.rect_tol, snap_cm: L.TRED.snap_cm };
const piece = { axis: "x", pos: 374, lo: 298, hi: 593 };            // перегородка кухня | гостиная; тянут её нижний конец
const by = (r: { rooms: { id: string }[] }, id: string) => r.rooms.find((q) => q.id === id) as unknown as { contour: Pt[]; areaM2: number } | undefined;

describe("Z81 · конец стены: тянется отрезок, а не вся линия", () => {
  const w = L.trWallEndWall(ROOMS, piece, 1, 12);
  it("стена конца — кусок на отрезке 10…374; ребро балкона на той же линии в неё входит", () => {
    expect(w.piece).toBe(true);
    expect([w.lo, w.hi]).toEqual([10, 374]);
    expect(w.edges.map((m: { room: string }) => m.room).sort()).toEqual(["kitchen-1", "outdoor-1"]);
  });
  it("−45 см: балкон растёт только на 58×45 см под кухней и в гостиную не заезжает; гостиная не тронута", () => {
    const r = L.trWallMove(ROOMS, [], w, -45, lim, 45);
    expect(r.ok).toBe(true);
    expect(r.rooms.map((q: { id: string }) => q.id).sort()).toEqual(["kitchen-1", "outdoor-1"]);       // гостиной среди сдвинутых нет
    const b = by(r, "outdoor-1")!;
    expect(b.contour.filter((p) => p[0] > 374 && p[1] < 593)).toEqual([]);                           // ни одной вершины балкона над линией 593 правее x = 374
    expect(b.contour.some((p) => p[0] === 374 && p[1] === 548)).toBe(true);                          // уступ на конце куска
    expect(r.areas.find((a: { id: string }) => a.id === "outdoor-1").after - r.areas.find((a: { id: string }) => a.id === "outdoor-1").before).toBeCloseTo(0.58 * 0.45, 1);
  });
});

describe("Z81 · подпись площади после тяги = подпись + изменение контура", () => {
  const w = L.trWallEndWall(ROOMS, piece, 1, 12);
  it("кухня 9,1 → 7,46 (было 8,63: площадь контура со стенами), балкон 1,1 → около 1,36 (было 6,59; ±0,05 — округление площадей контура)", () => {
    const r = L.trWallMove(ROOMS, [], w, -45, lim, 45);
    expect(by(r, "kitchen-1")!.areaM2).toBeCloseTo(7.46, 2);
    expect(by(r, "outdoor-1")!.areaM2).toBeCloseTo(1.36, 1);
  });
  it("85 см (телефон): кухня 9,1 − 3,10 = 6,00 м² по изменению, не 7,17 по контуру", () => {
    const r = L.trWallMove(ROOMS, [], w, -85, lim, 45);
    const k = by(r, "kitchen-1")!;
    expect(k.areaM2).toBeCloseTo(9.1 - 3.64 * 0.85, 1);
  });
  it("комната без подписи (площадь 0) — как раньше, площадь контура", () => {
    const rooms = ROOMS.map((q) => (q.id === "kitchen-1" ? { ...q, areaM2: 0 } : q));
    const r = L.trWallMove(rooms, [], L.trWallEndWall(rooms, piece, 1, 12), -45, lim, 45);
    expect(by(r, "kitchen-1")!.areaM2).toBeCloseTo(8.63, 2);
  });
  it("в странице подпись берётся из trAreaMoved (источник, не копия формулы)", () => {
    expect(html).toContain("areaM2:trAreaMoved({areaM2:r.areaM2, contour:P},Q,lim.rect_tol)");
    expect(html).toContain("Object.assign(w,{piece:true})");
  });
});
