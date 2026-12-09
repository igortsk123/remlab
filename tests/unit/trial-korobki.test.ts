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
  `const TR_GRID=32, TR_FS_MIN=0.14, trTextEm=(s)=>String(s).length*0.55, TR_EN=()=>false, trOutdoor=()=>false, window={__TOUR_EDITOR:{bez_otkryvaniya:'po_pravilu'}};\n${["TRLEAF", "TROPEN", "TRLAYOUT", "TRFURN", "TRLABEL"].map(cut).join("\n")}\nreturn {trPlanLayout, trFurnQuad, trFurnMarks, trfDoorBoxes, trLabelBoxes, trFitLabel};`,
)() as {
  trPlanLayout: (p: unknown[]) => { rooms: unknown[]; furn?: Item[] };
  trFurnQuad: (f: { c: Pt; w: number; d: number; rot: number }) => Pt[];
  trFurnMarks: (items: Item[], S: number, taken: Box[], em: (t: string) => number, en: boolean) => Mark[];
  trfDoorBoxes: (ops: unknown[]) => Box[];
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

  // тесная раскладка: 9 малышей вплотную (по 0,16 м через 0,2 м), на 45 px/м кружок диаметром 12 px шире самой коробки
  const tight = () => api.trPlanLayout([{ id: "p0", rooms: [room], openings: [], furniture: Array.from({ length: 9 }, (_, i) => ({ type: "тумба", c: [200 + i * 20, 200], w: 16, d: 16, rot: 0, h: 50, goods: i % 2 === 0, ru: "тумба " + i, en: "x" })) }]).furn!;
  const circles = (taken: Box[] = []) => api.trFurnMarks(tight(), 45, taken, em, false).filter((m) => m.num).map((m) => m.num!);

  it("кружки-номера не слипаются друг с другом и не лежат на подписи комнаты и на двери; тесно — мельче, не крупнее обычного", () => {
    const label = { x0: 2.2, x1: 3.4, y0: 1.8, y1: 2.2 };
    const door = api.trfDoorBoxes([{ kind: "door", pts: [[3.0, 2.0], [3.9, 2.0], [3.0, 2.0], [3.9, 2.0], [3.0, 2.9]] }, { kind: "window", pts: [[0, 0], [9, 9]] }]);
    expect(door).toHaveLength(2);                      // проём и полотно; окно — не считается
    const c = circles([label, ...door]);
    expect(c).toHaveLength(9);
    c.forEach((a, i) => {
      expect(a.r).toBeLessThanOrEqual(6 / 45 + 1e-9);
      expect(a.r).toBeGreaterThanOrEqual(4.5 / 45 - 1e-9);
      for (const b of c.slice(i + 1)) expect(Math.hypot(a.x - b.x, a.y - b.y), `${a.n}↔${b.n}`).toBeGreaterThanOrEqual(a.r + b.r - 1e-9);
      for (const z of [label, ...door]) expect(a.x + a.r <= z.x0 || a.x - a.r >= z.x1 || a.y + a.r <= z.y0 || a.y - a.r >= z.y1, `${a.n} на занятом`).toBe(true);
    });
  });

  it("просторно — кружок обычного размера", () => {
    const one = api.trFurnMarks([tight()[0]!], 45, [], em, false)[0]!.num!;
    expect(one.r).toBeCloseTo(6 / 45, 6);
  });

  const R1 = [{ id: "living", x: 1, y: 0.5, w: 6, d: 4 }];
  const quad = (x0: number, x1: number): Item => ({ pts: [[x0, 0.5], [x1, 0.5], [x1, 4.5], [x0, 4.5]], c: [(x0 + x1) / 2, 2.5], w: x1 - x0, d: 4, rot: 0, goods: false, flat: false, ru: "шкаф", en: "x" });
  const L1 = [{ t: "Гостиная", k: 1, a: { "font-weight": "600" } }];
  const R1r = { x: 1, y: 0.5, w: 6, d: 4 };

  it("подпись комнаты уходит с коробок в свободное место; ковёр не мешает", () => {
    const B = api.trLabelBoxes(R1, [], [quad(1, 5.2)])["living"]!;
    [...B.strict, ...B.loose].forEach((r) => expect(r.x).toBeGreaterThanOrEqual(5.2 - 6 / 32));
    const z = api.trFitLabel(B, L1, R1r)!;
    expect(z.cx - 0.3).toBeGreaterThanOrEqual(5.2 - 6 / 32);
    const rug = api.trFitLabel(api.trLabelBoxes(R1, [], [{ ...quad(1, 5.2), flat: true }])["living"], L1, R1r)!;
    expect(rug.cx).toBeCloseTo(4, 0);                  // ковёр подпись не двигает — как без мебели
  });

  it("коробки закрыли комнату целиком — подпись остаётся посреди (как раньше), не пропадает", () => {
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
