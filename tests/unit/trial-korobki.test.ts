// Коробки мебели на планах /try (план serye-korobki-01, T-20261208-29): геометрия 2D ровно по ответу, крупные подписаны, мелкие — номер; контракт и правка planwalk.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { floorplanResult } from "@/contracts/trial";

type Pt = [number, number];
type Item = { pts: Pt[]; c: Pt; w: number; d: number; rot: number; goods: boolean; flat: boolean; ru: string; en: string };
type Box = { x0: number; x1: number; y0: number; y1: number };
type Mark = { it: Item; text?: { x: number; y: number; fs: number; ang: number; t: string }; num?: { x: number; y: number; r: number; n: number; t: string } };

const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (n: string) => {
  const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return html.slice(a, b);
};
const api = new Function(
  `const TR_EN=()=>false, trOutdoor=()=>false, window={__TOUR_EDITOR:{bez_otkryvaniya:'po_pravilu'}};\n${["TRLEAF", "TROPEN", "TRLAYOUT", "TRFURN"].map(cut).join("\n")}\nreturn {trPlanLayout, trFurnQuad, trFurnMarks};`,
)() as {
  trPlanLayout: (p: unknown[]) => { rooms: unknown[]; furn?: Item[] };
  trFurnQuad: (f: { c: Pt; w: number; d: number; rot: number }) => Pt[];
  trFurnMarks: (items: Item[], S: number, taken: Box[], em: (t: string) => number, en: boolean) => Mark[];
};

const room = { id: "living", bbox: { x: 100, y: 50, w: 600, d: 400 }, contour: [[100, 50], [700, 50], [700, 450], [100, 450]], flags: [] };
const furn = [
  { type: "диван", c: [300, 150], w: 220, d: 90, rot: 0, h: 85, goods: true, ru: "диван", en: "sofa" },
  { type: "кровать", c: [500, 300], w: 160, d: 200, rot: 90, h: 55, goods: false, ru: "кровать", en: "bed" },
  { type: "тумба прикроватная", c: [150, 400], w: 45, d: 40, rot: 0, h: 50, goods: false, ru: "тумбочка", en: "bedside table" },
];
const em = (t: string) => t.length * 0.55;
const close = (got: Pt[], want: Pt[]) => want.forEach((p, i) => { expect(got[i]![0]).toBeCloseTo(p[0], 3); expect(got[i]![1]).toBeCloseTo(p[1], 3); });

describe("коробки мебели на 2D-плане /try", () => {
  it("углы — центр, размер и поворот по часовой при y вниз, как в 3D", () => {
    close(api.trFurnQuad({ c: [100, 100], w: 40, d: 20, rot: 0 }), [[80, 90], [120, 90], [120, 110], [80, 110]]);
    close(api.trFurnQuad({ c: [100, 100], w: 40, d: 20, rot: 90 }), [[110, 80], [110, 120], [90, 120], [90, 80]]);
  });

  it("перевод в метры схемы — тот же, что у комнат; без мебели раскладка прежняя", () => {
    expect(Object.keys(api.trPlanLayout([{ id: "p0", rooms: [room], openings: [] }])).sort()).toEqual(["labels", "ops", "rooms", "tf"]);
    const L = api.trPlanLayout([{ id: "p0", rooms: [room], openings: [], furniture: furn }]);
    expect(L.furn!.map((f) => [f.c, f.w, f.d, f.goods])).toEqual([[[2, 1], 2.2, 0.9, true], [[4, 2.5], 1.6, 2, false], [[0.5, 3.5], 0.45, 0.4, false]]);
    close(L.furn![0]!.pts, [[0.9, 0.55], [3.1, 0.55], [3.1, 1.45], [0.9, 1.45]]);
  });

  const items = () => api.trPlanLayout([{ id: "p0", rooms: [room], openings: [], furniture: furn }]).furn!;
  const kinds = (S: number, taken: Box[] = []) => Object.fromEntries(api.trFurnMarks(items(), S, taken, em, false).map((m) => [m.it.ru, m.text ? "подпись" : "номер"]));

  it("крупные подписаны, мелкие — номер; на узком экране подписей меньше", () => {
    expect(kinds(100)).toEqual({ диван: "подпись", кровать: "подпись", тумбочка: "подпись" });
    expect(kinds(45)).toEqual({ диван: "подпись", кровать: "подпись", тумбочка: "номер" });
    expect(kinds(15)).toEqual({ диван: "подпись", кровать: "номер", тумбочка: "номер" });
  });

  it("подпись коробки не ложится на подпись комнаты: сдвиг внутри коробки или номер; ковёр не подписывается", () => {
    const free = api.trFurnMarks(items(), 100, [], em, false).find((m) => m.it.ru === "диван")!.text!;
    expect([free.x, free.y]).toEqual([2, 1]);
    const moved = api.trFurnMarks(items(), 100, [{ x0: 1.8, x1: 2.2, y0: 0.9, y1: 1.1 }], em, false).find((m) => m.it.ru === "диван")!.text!;
    expect(moved.x).not.toBe(2);
    const rug = { ...items()[0]!, flat: true };
    expect(api.trFurnMarks([rug], 100, [], em, false)).toEqual([]);
  });

  it("номер не накрывает подпись комнаты: коробка под подписью целиком — кружок у её края", () => {
    const label = { x0: 0.3, x1: 0.7, y0: 3.35, y1: 3.65 };
    const n = api.trFurnMarks([items()[2]!], 45, [label], em, false)[0]!.num!;
    expect(n.x + n.r <= label.x0 || n.x - n.r >= label.x1 || n.y + n.r <= label.y0 || n.y - n.r >= label.y1).toBe(true);
    expect(Math.hypot(n.x - 0.5, n.y - 3.5)).toBeLessThan(0.45);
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
