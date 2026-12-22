import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Косая стена в правке плана (владелец TG 7339/7344): удалить можно (кусок → проём, как у прямой), двигать — нельзя.
// Код — прямо из `flat215-demo/index.html` (блок `TRED PURE`); подключение к странице — проверка текста.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const NAMES = ["TRED", "trWallFrom", "trWallPiece", "trSlantPiece", "trOpeningCheck"];
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const L = new Function("window", `${head}\n;return {${NAMES.map((n) => `${n}: typeof ${n}==='undefined'?undefined:${n}`).join(",")}};`)({}) as Record<string, any>;

type Pt = [number, number];
const poly = (id: string, c: Pt[]) => {
  const xs = c.map((p) => p[0]), ys = c.map((p) => p[1]), x = Math.min(...xs), y = Math.min(...ys);
  return { id, bbox: { x, y, w: Math.max(...xs) - x, d: Math.max(...ys) - y }, contour: c };
};
// «а» и «б» делят косую стену (200,0)–(300,100); у «в» такая же стена одна (наружная)
const A = poly("a", [[0, 0], [200, 0], [300, 100], [300, 300], [0, 300]]);
const B = poly("b", [[200, 0], [400, 0], [400, 100], [300, 100]]);
const V = poly("v", [[0, 0], [200, 0], [300, 100], [300, 300], [0, 300]]);
const S = Math.SQRT1_2, LEN = Math.hypot(100, 100);
const edge = { a: [200, 0] as Pt, u: [S, S] as Pt, L: LEN };
const near = 45, tol = 12;

describe("косая стена: кусок до ближайшего перехода (вершина или край проёма на ней)", () => {
  it("ребро не по осям раньше отдавало {skew}; теперь — кусок на всю косую стену, общая стена знает обе комнаты", () => {
    expect(L.trWallFrom([A, B], edge, tol).skew).toBe(true);        // тянуть по-прежнему нельзя
    const pc = L.trWallPiece([A, B], [], edge, [250, 50], near, tol);
    expect(pc.slant).toBe(true);
    expect(pc.len).toBeCloseTo(LEN, 5);
    expect(pc.A).toEqual([200, 0]); expect(pc.B[0]).toBeCloseTo(300, 5); expect(pc.B[1]).toBeCloseTo(100, 5);
    expect(pc.rooms.sort()).toEqual(["a", "b"]);
    expect(pc.exterior).toBe(false);
    expect(pc.ends).toEqual([{ type: "corner" }, { type: "corner" }]);
    expect(pc.wall.slant).toBe(true); expect(pc.wall.axis).toBe("");
  });
  it("наружная косая стена (одна комната) — `exterior`: её, как и прямую наружную, не удаляют", () => {
    const pc = L.trWallPiece([V], [], edge, [250, 50], near, tol);
    expect(pc.slant).toBe(true); expect(pc.exterior).toBe(true); expect(pc.rooms).toEqual(["v"]);
  });
  it("дверь на косой стене делит её на куски; нажали на саму дверь — это проём", () => {
    const door = [{ kind: "door", c: [250, 50] as Pt, widthCm: 40, exterior: false }];
    const a = L.trWallPiece([A, B], door, edge, [210, 10], near, tol), b = L.trWallPiece([A, B], door, edge, [290, 90], near, tol);
    expect([a.lo, b.hi]).toEqual([0, LEN]);
    expect(a.hi).toBeCloseTo(LEN / 2 - 20, 5); expect(b.lo).toBeCloseTo(LEN / 2 + 20, 5);
    expect(a.ends).toEqual([{ type: "corner" }, { type: "opening", i: 0 }]);
    expect(L.trWallPiece([A, B], door, edge, [250, 50], near, tol)).toEqual({ opening: 0 });
  });
  it("дверь на ДРУГОЙ стене у самого угла косую не режет", () => {
    const door = [{ kind: "door", c: [300, 130] as Pt, widthCm: 60, exterior: false }];   // на стене x = 300, ниже угла (300,100)
    const pc = L.trWallPiece([A, B], door, edge, [250, 50], near, tol);
    expect(pc.len).toBeCloseTo(LEN, 5);
  });
  it("ребра комнат вдоль этой линии нет — по-прежнему {skew} (в плане такого куска нет)", () => {
    expect(L.trWallPiece([A, B], [], { a: [0, 0], u: [0.6, 0.8], L: 100 }, [30, 40], near, tol).skew).toBe(true);
  });
  it("прямая стена не затронута: кусок как был, `slant` нет", () => {
    const pc = L.trWallPiece([A, B], [], { a: [0, 0] as Pt, u: [1, 0] as Pt, L: 200 }, [100, 0], near, tol);
    expect(pc.slant).toBeUndefined(); expect([pc.axis, pc.pos, pc.lo, pc.hi]).toEqual(["y", 0, 0, 200]);
  });
  it("косой кусок как проём: ширина = длина куска, проверка ширины проёма та же, что у прямой", () => {
    expect(L.trOpeningCheck("opening", Math.round(LEN), LEN, L.TRED).ok).toBe(true);
    expect(L.trOpeningCheck("opening", 700, 700, L.TRED)).toMatchObject({ ok: false, why: "open_width" });
  });
});

describe("косая стена: подключение на странице", () => {
  it("кусок выбирается без отказа; ручек (середина, концы), режимов «С соседними / Только эту» и стрелок у косого нет", () => {
    expect(html).toContain("const slant=!!(W.piece&&W.piece.slant);");
    expect(html).toContain("if(W.piece&&tf&&!W.delta&&!slant){const ends=");
    expect(html).toContain("if(h&&!slant&&d2(p,h)<=tol){");
    expect(html).toContain("if(!sl)mk('circle',{cx:h[0],cy:h[1]");
    expect(html).toContain("if(W.piece&&!W.delta&&!sl)[0,1].forEach(");
    expect(html).toContain("!(W.piece&&W.piece.slant)&&(W.piece||");
    expect(html).toContain("if(!sl){   // стрелки — только у прямой стены");
  });
  it("«Удалить» — тот же путь, что у прямой: кусок становится проёмом на всю длину по середине куска", () => {
    expect(html).toContain("cen=pc.slant?[(pc.A[0]+pc.B[0])/2,(pc.A[1]+pc.B[1])/2]:");
    expect(html).toContain("function troPieceEndPt(pc,i){ if(pc.slant)return i?pc.B:pc.A;");
    expect(html).toContain("function troWallMid(W,delta){ const w=W.wall; if(w.slant)");
  });
  it("после удаления косой «шрама» нет: проём между двумя комнатами красится цветом пола и по толщине полосы стены", () => {
    expect(html).toContain("inner:!!(side[0]&&side[1])&&!side.some(x=>(x.r.flags||[]).includes('outdoor'))");
    expect(html).toContain("const GAP=o.kind==='gap'&&o.inner?'#FBFAF7':'#fff';");
    expect(html).toContain("gb=trGapBand(inW,a,b,o.t); GT=gb.GT;");   // Z112: ширина по граням стены в трёх местах проёма (было h*2+0.03, предел 25 см)
    expect(html).toContain("stroke:GAP,'stroke-width':o.main===false?0:GT");
    expect(html).toContain("stroke:GAP,'stroke-width':GT}));");
  });
  it("подсказка косого куска: можно удалить, двигать нельзя; тянуть косую в целом по-прежнему отказ", () => {
    expect(html).toContain("Её можно удалить, двигать нельзя");
    expect(html).toContain("if(pc.skew){TRO.err='wall_skew'; return flatPlan();}");
  });
});
