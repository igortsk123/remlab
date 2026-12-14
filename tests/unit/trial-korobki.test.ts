// Коробки мебели на планах /try (план serye-korobki-01, T-20261208-29): геометрия 2D ровно по ответу; мебель — значками вида сверху, как на турах «Этажи», без номеров и подписей
// у предметов (владелец TG 4115–4117), тёплая/серая заливка; подпись комнаты уходит с мебели; контракт и правка planwalk.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { floorplanResult } from "@/contracts/trial";

type Pt = [number, number];
type Item = { type?: string; pts: Pt[]; c: Pt; w: number; d: number; rot: number; goods: boolean; flat: boolean; ru: string; en: string };
type Shape = [string, Record<string, unknown>];
type Pal = Record<"soft" | "pad" | "wood" | "white" | "rug" | "water" | "dark" | "line", string>;

const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (n: string) => {
  const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return html.slice(a, b);
};
const api = new Function(
  `const TR_GRID=32, TR_FS_MIN=0.14, trTextEm=(s)=>String(s).length*0.55, TR_EN=()=>false, trOutdoor=()=>false, window={__TOUR_EDITOR:{bez_otkryvaniya:'po_pravilu'}};\n${["TRLEAF", "TROPEN", "TRLAYOUT", "TRICON", "TRLABEL"].map(cut).join("\n")}\nreturn {trPlanLayout, trFurnQuad, trIconShapes, trIconPal, TRI_WARM, TRI_GREY, TRI_DEF, trLabelBoxes, trFitLabel};`,
)() as {
  trPlanLayout: (p: unknown[]) => { rooms: unknown[]; furn?: Item[] };
  trFurnQuad: (f: { c: Pt; w: number; d: number; rot: number }) => Pt[];
  trIconShapes: (type: string, w: number, d: number, pal?: Pal) => Shape[];
  trIconPal: (goods: boolean, etazhi: boolean) => Pal;
  TRI_WARM: Pal;
  TRI_GREY: Pal;
  TRI_DEF: Pal;
  trLabelBoxes: (R: unknown[], doors: unknown[], furn?: Item[]) => Record<string, { strict: Rect[]; loose: Rect[]; alt?: unknown }>;
  trFitLabel: (B: unknown, L: { t: string; k: number; a?: object }[], r: { w: number; d: number; x: number; y: number }) => { fs: number; cx: number; cy: number; n: number } | null;
};
type Rect = { x: number; y: number; w: number; h: number };

const room = { id: "living", bbox: { x: 100, y: 50, w: 600, d: 400 }, contour: [[100, 50], [700, 50], [700, 450], [100, 450]], flags: [] };
const furn = [
  { type: "диван", c: [300, 150], w: 220, d: 90, rot: 0, h: 85, goods: true, ru: "диван", en: "sofa" },
  { type: "кровать", c: [500, 300], w: 160, d: 200, rot: 90, h: 55, goods: false, ru: "кровать", en: "bed" },
  { type: "тумба прикроватная", c: [150, 400], w: 45, d: 40, rot: 0, h: 50, goods: false, ru: "тумбочка", en: "bedside table" },
];
const close = (got: Pt[], want: Pt[]) => want.forEach((p, i) => { expect(got[i]![0]).toBeCloseTo(p[0], 3); expect(got[i]![1]).toBeCloseTo(p[1], 3); });
const fills = (s: Shape[]) => s.map(([, a]) => String(a.fill ?? "none")).filter((f) => f !== "none");

describe("коробки мебели на 2D-плане /try", () => {
  it("углы — центр, размер и поворот по часовой при y вниз, как в 3D", () => {
    close(api.trFurnQuad({ c: [100, 100], w: 40, d: 20, rot: 0 }), [[80, 90], [120, 90], [120, 110], [80, 110]]);
    close(api.trFurnQuad({ c: [100, 100], w: 40, d: 20, rot: 90 }), [[110, 80], [110, 120], [90, 120], [90, 80]]);
  });

  it("перевод в метры схемы — тот же, что у комнат; тип предмета доезжает до значка; без мебели раскладка прежняя", () => {
    expect(Object.keys(api.trPlanLayout([{ id: "p0", rooms: [room], openings: [] }])).sort()).toEqual(["labels", "ops", "rooms", "tf"]);
    const L = api.trPlanLayout([{ id: "p0", rooms: [room], openings: [], furniture: furn }]);
    expect(L.furn!.map((f) => [f.type, f.c, f.w, f.d, f.goods])).toEqual([["диван", [2, 1], 2.2, 0.9, true], ["кровать", [4, 2.5], 1.6, 2, false], ["тумба прикроватная", [0.5, 3.5], 0.45, 0.4, false]]);
    close(L.furn![0]!.pts, [[0.9, 0.55], [3.1, 0.55], [3.1, 1.45], [0.9, 1.45]]);
  });

  it("у предмета нет подписей и номеров: на странице не осталось кода кружков и надписей коробок", () => {
    for (const s of ["trFurnMarks", "trfSpot", "trfDoorBoxes", "data-furn-num", "data-furn-label", "data-tr-furn-marks", "номер — нажмите"]) expect(html.includes(s), s).toBe(false);
  });

  it("значки: тот же рисунок, заливка тёплая (товар есть) или серая (нет); у «Этажей» — прежняя палитра", () => {
    expect(api.trIconPal(true, false)).toBe(api.TRI_WARM);
    expect(api.trIconPal(false, false)).toBe(api.TRI_GREY);
    expect(api.trIconPal(false, true)).toBe(api.TRI_DEF);
    expect(api.trIconPal(true, true)).toBe(api.TRI_DEF);
    for (const t of ["диван", "кровать", "шкаф", "стол обеденный", "кухня-ряд", "ванна", "унитаз", "раковина", "неведомая штука"]) {
      const warm = api.trIconShapes(t, 2, 0.9, api.TRI_WARM), grey = api.trIconShapes(t, 2, 0.9, api.TRI_GREY);
      expect(warm.map((s) => s[0]), t).toEqual(grey.map((s) => s[0]));        // рисунок один, меняется только цвет
      expect(fills(warm).join()).not.toBe(fills(grey).join());
      warm.forEach(([, a]) => { const f = String(a.fill ?? "none"); expect(f === "none" || Object.values(api.TRI_WARM).includes(f), `${t} ${f}`).toBe(true); });
      grey.forEach(([, a]) => { const f = String(a.fill ?? "none"); expect(f === "none" || Object.values(api.TRI_GREY).includes(f), `${t} ${f}`).toBe(true); });
    }
    expect(api.trIconShapes("диван", 2, 0.9).length).toBeGreaterThan(3);      // без палитры — «Этажи» как были
    expect(api.trIconShapes("неведомая штука", 1, 1, api.TRI_GREY)).toHaveLength(1);   // незнакомый тип — скруглённый прямоугольник
  });

  it("слой значков и тап по названию в странице; коробок-полигонов нет, подписи комнат над значками", () => {
    expect(html).toContain("function trFurnLayer(svg,items){ return trIconLayer(");
    expect(html).toContain("trIconPal(it.goods,trIconsOn())");
    expect(html).toContain("trFurnDraw(svg,FURN,VB);");
    expect(html).not.toContain("trfFill");
  });

  const R1 = [{ id: "living", x: 1, y: 0.5, w: 6, d: 4 }];
  const quad = (x0: number, x1: number): Item => ({ pts: [[x0, 0.5], [x1, 0.5], [x1, 4.5], [x0, 4.5]], c: [(x0 + x1) / 2, 2.5], w: x1 - x0, d: 4, rot: 0, goods: false, flat: false, ru: "шкаф", en: "x" });
  const L1 = [{ t: "Гостиная", k: 1, a: { "font-weight": "600" } }];
  const R1r = { x: 1, y: 0.5, w: 6, d: 4 };

  it("подпись комнаты уходит со значков мебели в свободное место", () => {
    const B = api.trLabelBoxes(R1, [], [quad(1, 5.2)])["living"]!;
    [...B.strict, ...B.loose].forEach((r) => expect(r.x).toBeGreaterThanOrEqual(5.2 - 6 / 32));
    const z = api.trFitLabel(B, L1, R1r)!;
    expect(z.cx - 0.3).toBeGreaterThanOrEqual(5.2 - 6 / 32);
  });

  it("с ковра подпись тоже уходит, когда есть куда; ковёр на всю комнату — подпись остаётся на нём той же", () => {
    const kover = (x0: number, x1: number) => [{ ...quad(x0, x1), flat: true }];
    const chast = api.trFitLabel(api.trLabelBoxes(R1, [], kover(1, 4.2))["living"], L1, R1r)!;
    expect(chast.cx - 0.5).toBeGreaterThanOrEqual(4.2 - 6 / 32);
    const ves = api.trFitLabel(api.trLabelBoxes(R1, [], kover(0.9, 7.1))["living"], L1, R1r)!;
    expect(ves).toEqual(api.trFitLabel(api.trLabelBoxes(R1, [])["living"], L1, R1r));
  });

  it("дверь — препятствие: мимо ковра только через дверь — подпись остаётся на прежнем месте", () => {
    const kover = [{ ...quad(1, 4.2), flat: true }];
    const dver = [{ kind: "door", pts: [[7, 0.5], [7, 4.5], [7, 0.5], [2, 0.5], [7, 5.5]] }];   // правая часть комнаты — под открыванием
    const s = api.trFitLabel(api.trLabelBoxes(R1, dver, kover)["living"], L1, R1r)!;
    expect(s).toEqual(api.trFitLabel(api.trLabelBoxes(R1, dver)["living"], L1, R1r));
  });

  it("мимо ковра — только узкая щель: подпись не мельчает ради ковра", () => {
    const bez = api.trFitLabel(api.trLabelBoxes(R1, [])["living"], L1, R1r)!;
    const shchel = api.trFitLabel(api.trLabelBoxes(R1, [], [{ ...quad(1, 6.4), flat: true }])["living"], L1, R1r)!;
    expect(shchel.fs).toBeCloseTo(bez.fs, 6);
  });

  it("мебель закрыла комнату целиком — подпись остаётся посреди (как раньше), не пропадает", () => {
    const z = api.trFitLabel(api.trLabelBoxes(R1, [], [quad(0.9, 7.1)])["living"], L1, R1r)!;
    expect(z.n).toBe(1);
    expect(z.fs).toBeGreaterThanOrEqual(0.14);
  });

  it("контракт результата принимает и сохраняет мебель панели", () => {
    const panel = floorplanResult.shape.panels.element;
    const p = { id: "p0", title: "Plan 1", rooms: [], walls: [], openings: [], furniture: furn };
    expect(panel.parse(p).furniture).toEqual(furn);
    expect(panel.safeParse({ ...p, furniture: [{ ...furn[0], w: 0 }] }).success).toBe(false);
  });

  it("3D (planwalk): правка на два цвета на месте", () => {
    const pw = readFileSync("public/vendor/planwalk/planwalk.html", "utf8");
    for (const s of ['P.key==="x-tovar"||p(P)', 'goods:p.goods,center:p.center', 'goods:x["x-tovar"]', 'n.goods?"f:goods":"f:nogoods"', '"f:goods":"#d59a78","f:nogoods":"#b0b0ad"']) expect(pw.split(s).length, s).toBe(2);
  });
});
