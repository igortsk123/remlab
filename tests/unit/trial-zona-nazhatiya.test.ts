import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z67 (владелец TG 7211): область нажатия в правке больше видимой — правило одно, число в одном месте, при споре двух целей ближайшая.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
type Pt = [number, number];
const room = (id: string, x: number, y: number, w: number, d: number) => ({ id, bbox: { x, y, w, d }, contour: [[x, y], [x + w, y], [x + w, y + d], [x, y + d]] as Pt[] });

const ruleSrc = cut("const TRO_HIT=", "Object.assign(TRE_TXT,{");
const edgeSrc = cut("function troEdge(", "// рабочая копия проёмов");
const wallAtSrc = cut("function troWallAt(", "// Р6.");
const geomSrc = cut("function trPolyOf(", "function trPolyDist(");

const make = (hover: boolean, rooms: ReturnType<typeof room>[]) => {
  const stubs = "const TRO_MIN=40; const troToCm=(tf,p)=>[(p[0]-tf.ox)*100+tf.x0,(p[1]-tf.top)*100+tf.y0]; const troTf=()=>({ox:0,top:0,x0:0,y0:0}); const troPanels=()=>[{id:'p',rooms:ROOMS}];";
  const src = [geomSrc, stubs, ruleSrc, edgeSrc, wallAtSrc, "return {troHitPx, troTarget, troWallAt, TRO_HIT};"].join("\n");
  return new Function("window", "ROOMS", src)({ matchMedia: () => ({ matches: hover }) }, rooms) as {
    troHitPx: () => number; troTarget: (a: number | null, b: number | null, h: number) => string | null;
    troWallAt: (p: Pt, tol: number) => { edge: { d: number; a: Pt } } | null; TRO_HIT: { pc: number; phone: number };
  };
};

// два соседних кабинета и узкая кладовка: стены x = 300 и x = 360 (60 см друг от друга)
const rooms = [room("a", 0, 0, 300, 300), room("k", 300, 0, 60, 300), room("b", 360, 0, 240, 300)];

describe("Z67 · правило одно, число одно", () => {
  it("радиус — из одной таблицы TRO_HIT: ПК и телефон (hover:none); старого TRO_TOL_PX нет", () => {
    const pc = make(false, rooms), ph = make(true, rooms);
    expect(pc.troHitPx()).toBe(pc.TRO_HIT.pc); expect(ph.troHitPx()).toBe(ph.TRO_HIT.phone);
    expect(pc.TRO_HIT.pc).toBeGreaterThan(22); expect(ph.TRO_HIT.phone).toBeGreaterThan(pc.TRO_HIT.pc);   // раньше 22 для всех
    expect(html).not.toContain("TRO_TOL_PX");
    expect(html.match(/TRO_HIT=\{/g)).toHaveLength(1);
  });
  it("в `troDown` и других нажатиях нет своих чисел: радиус только `troHitPx()`, без `tol*1.3`", () => {
    expect(html).toContain("tol=troHitPx()/m.a");
    expect(html).not.toContain("tol*1.3");
  });
});

describe("Z67 · щелчок рядом со стеной выбирает стену", () => {
  // масштаб: ПК 50 px на метр, телефон 30 px на метр → см на px
  const wallAt = (px: number, scale: number, hover: boolean, xcm: number) => {
    const L = make(hover, rooms), p: Pt = [(xcm + px / scale * 100) / 100, 1.5];
    return L.troWallAt(p, L.troHitPx() / scale);
  };
  it("ПК: 8 px от стены — стена выбрана; дальше радиуса — нет", () => {
    expect(wallAt(8, 50, false, 0)).not.toBeNull();
    expect(wallAt(8, 50, false, 600)).not.toBeNull();
    expect(wallAt(60, 50, false, 0)).toBeNull();
  });
  it("375 (телефон): 18 px от стены — стена выбрана; дальше радиуса — нет", () => {
    expect(wallAt(18, 30, true, 0)).not.toBeNull();
    expect(wallAt(-90, 30, true, 0)).toBeNull();
  });
  it("между двумя близкими стенами выбирается ближняя", () => {
    const L = make(false, rooms), tol = L.troHitPx() / 50;
    const near300 = L.troWallAt([3.1, 1.5], tol)!, near360 = L.troWallAt([3.5, 1.5], tol)!;
    expect([near300.edge.a[0], near360.edge.a[0]]).toEqual([300, 360]);
    expect(near300.edge.d).toBeCloseTo(10, 5); expect(near360.edge.d).toBeCloseTo(10, 5);
  });
});

describe("Z67 · проём и стена — по ближайшей", () => {
  const T = make(false, rooms).troTarget, hit = 30;
  it("на самом проёме выбирается проём (он лежит на стене — запас)", () => { expect(T(0, 0, hit)).toBe("op"); expect(T(4, 0, hit)).toBe("op"); });
  it("у стены рядом с проёмом выбирается стена, а не дальний проём", () => { expect(T(25, 2, hit)).toBe("wall"); });
  it("одна цель в зоне — она; ни одной — null", () => {
    expect(T(20, null, hit)).toBe("op"); expect(T(null, 20, hit)).toBe("wall"); expect(T(40, 35, hit)).toBeNull(); expect(T(null, null, hit)).toBeNull();
  });
});
