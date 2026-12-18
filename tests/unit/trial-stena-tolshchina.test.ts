import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// T-20261218-udalenie-steny, фаза 1б (владелец TG 7699, лист z47-019): сдвинул одну стену — толщины остальных не меняются.
// Раньше после любой правки геометрии `trWalls` становился пустым, и план рисовал все края обводкой одной толщины.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};

type Pt = [number, number];
type Strip = { win: boolean; rings: Pt[][] };
type Room = { id: string; poly: Pt[] };

const build = () => {
  const src = cut("let TR_H0=null;", "\n// схема плана заново") + "\nreturn trWallsEdited;";
  const trInPoly = new Function(`${cut("function trInPoly(", "\n}")}\n}\nreturn trInPoly;`)();
  return new Function("trInPoly", src)(trInPoly) as (rooms: Room[], L0: { walls: Strip[]; rooms: Room[] }) => Strip[];
};

// полоса по оси: от a до b, половина толщины h в обе стороны
const band = (a: Pt, b: Pt, h: number): Strip => {
  const L = Math.hypot(b[0] - a[0], b[1] - a[1]), nx = (-(b[1] - a[1]) / L) * h, ny = ((b[0] - a[0]) / L) * h;
  return { win: false, rings: [[[a[0] + nx, a[1] + ny], [b[0] + nx, b[1] + ny], [b[0] - nx, b[1] - ny], [a[0] - nx, a[1] - ny]]] };
};
const thick = (s: Strip) => {
  const ring = s.rings[0] as Pt[], xs = ring.map((p) => p[0]), ys = ring.map((p) => p[1]);
  return +Math.min(Math.max(...xs) - Math.min(...xs), Math.max(...ys) - Math.min(...ys)).toFixed(3);
};
const near = (s: Strip, x: number, y: number) => {
  const ring = s.rings[0] as Pt[], xs = ring.map((p) => p[0]), ys = ring.map((p) => p[1]);
  return x >= Math.min(...xs) - 1e-6 && x <= Math.max(...xs) + 1e-6 && y >= Math.min(...ys) - 1e-6 && y <= Math.max(...ys) + 1e-6;
};

// две комнаты: наружные стены 20 см (h=0.1), перегородка 6 см (h=0.03), левая наружная 40 см (h=0.2)
const A: Room = { id: "a", poly: [[0, 0], [4, 0], [4, 3], [0, 3]] };
const B: Room = { id: "b", poly: [[4, 0], [7, 0], [7, 3], [4, 3]] };
const L0 = {
  rooms: [A, B],
  walls: [
    band([0, 0], [7, 0], 0.1), band([0, 3], [7, 3], 0.1), band([7, 0], [7, 3], 0.1),
    band([0, 0], [0, 3], 0.2), band([4, 0], [4, 3], 0.03),
  ],
};

describe("1б: толщины стен после правки геометрии — с исходного плана", () => {
  it("сдвинули перегородку на 50 см: наружные остаются 20 и 40 см, перегородка — 6 см (не одна толщина на все)", () => {
    const trWallsEdited = build();
    const A2: Room = { id: "a", poly: [[0, 0], [4.5, 0], [4.5, 3], [0, 3]] };
    const B2: Room = { id: "b", poly: [[4.5, 0], [7, 0], [7, 3], [4.5, 3]] };
    const W = trWallsEdited([A2, B2], L0);
    expect(W.length).toBeGreaterThan(0);
    const th = W.map(thick);
    expect(new Set(th)).toEqual(new Set([0.2, 0.4, 0.06]));
    const left = W.filter((s) => near(s, -0.2, 1.5) && thick(s) === 0.4);
    expect(left.length).toBeGreaterThan(0);
    const part = W.filter((s) => near(s, 4.5, 1.5) && thick(s) === 0.06);
    expect(part.length).toBeGreaterThan(0);
    expect(W.some((s) => near(s, 4, 1.5) && thick(s) === 0.06 && !near(s, 4.5, 1.5))).toBe(false);
  });

  it("без правок полосы совпадают по толщине с исходными", () => {
    const trWallsEdited = build();
    const W = trWallsEdited([A, B], L0);
    expect(new Set(W.map(thick))).toEqual(new Set([0.2, 0.4, 0.06]));
  });

  it("на стыке тонкой и толстой стены нет выступа: полоса кончается на внешней грани соседней", () => {
    const trWallsEdited = build();
    const W = trWallsEdited([A, B], L0), top = W.filter((s) => near(s, 2, 0) && thick(s) === 0.2)[0];
    const xs = (top!.rings[0] as Pt[]).map((p) => p[0]);
    expect(Math.min(...xs)).toBeCloseTo(-0.2, 3);   // упирается в левую стену 40 см до её наружной грани
  });

  it("фаза 1: светлая линия снятой стены не доходит до осей соседних стен (нет «засечек») — и со полосами, и в запасном режиме", () => {
    const g = cut("let GT=o.t, A=a, B=b;", "el('line',{x1:A[0]");
    expect(g).toContain("if((GAP!=='#fff'||P.trWallsSyn)&&SW&&o.main!==false)");
    expect(g).toContain("A=[a[0]+ux*ta,a[1]+uy*ta]; B=[b[0]-ux*tb,b[1]-uy*tb];");   // со стенами из полос — до внутренней грани соседней
    expect(g).toContain("else if(GAP!=='#fff'&&!SW&&o.main!==false)");
    expect(g).toContain("A=[a[0]+ux*t,a[1]+uy*t]; B=[b[0]-ux*t,b[1]-uy*t];");          // без полос — до грани обводки комнаты
  });

  it("tcfReplan строит полосы по исходной толщине, а не отдаёт пустой список", () => {
    const rp = cut("function tcfReplan(", "\n}");
    expect(rp).toContain("trWallsEdited(");
    expect(rp).not.toContain("trWalls:same?L.walls||[]:[]");
  });
});
