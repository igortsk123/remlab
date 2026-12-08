import { readFileSync } from "node:fs";
import * as React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";
import { PlanSvg } from "@/components/trial/PlanEdit2D";
import type { TrialOwnerPanel } from "@/contracts/trial";
import { DOOR_LEAF_DEG, DOUBLE_DOOR_CM, doorLeaves, geo, initOps, type Pt } from "@/lib/trial/plan-edit";
import { ownerPanels, planFacts } from "@/lib/trial/repo-owner-plan";
import { injectTour } from "@/lib/trial/tour-page";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import TRIAL_ROOM from "@/tools/scout/rules/trial-room.json";

// ДВЕРИ В 2D БЕЗ ДУГ (T-20261208-13; владелец TG 4557, промпт v4 § 4): распашная дверь — отрезок полотна от петли под 30° к закрытому положению
// в сторону открывания, длина — ширина проёма; двустворчатая — два полотна. Результат /try и страница «этажи» (`PlanSvg`) и тур (`index.html`).
vi.stubGlobal("React", React);                       // vitest собирает .tsx классическим JSX — React нужен глобально
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");

/** Угол отрезка к закрытому положению (петля → другой конец) и сторона открывания (скаляр с нормалью), град. */
function measure(h: Pt, e: Pt, closed: Pt, normal: Pt) {
  const v: Pt = [e[0] - h[0], e[1] - h[1]], d: Pt = [closed[0] - h[0], closed[1] - h[1]];
  const L = Math.hypot(...v), cos = (v[0] * d[0] + v[1] * d[1]) / (L * Math.hypot(...d));
  return { len: L, deg: (Math.acos(Math.max(-1, Math.min(1, cos))) * 180) / Math.PI, side: Math.sign(v[0] * normal[0] + v[1] * normal[1]) };
}
const angleOk = (deg: number) => { expect(deg).toBeGreaterThan(29); expect(deg).toBeLessThan(31); };

// стены: горизонтальная, вертикальная и косая; проёмы — посередине
const walls = [
  { a: [0, 0] as Pt, b: [600, 0] as Pt, t: 20, exterior: true },
  { a: [600, 0] as Pt, b: [600, 400] as Pt, t: 10, exterior: false },
  { a: [0, 400] as Pt, b: [300, 700] as Pt, t: 10, exterior: false },
];
const panel = (openings: TrialOwnerPanel["openings"]): TrialOwnerPanel => ({
  id: "p0", title: null, sheet: null, walls, openings,
  rooms: [{ id: "p0-r0", srcId: "r0", name: "Комната", areaM2: 24, contour: [[0, 0], [600, 0], [600, 400], [0, 400]] }],
});
const door = (key: string, c: Pt, widthCm: number, extra: Partial<TrialOwnerPanel["openings"][number]> = {}) => ({ key, kind: "door" as const, c, widthCm, exterior: false, ...extra });
const render = (p: TrialOwnerPanel) => renderToStaticMarkup(React.createElement(PlanSvg, {
  panel: p, gs: p.walls.map(geo), vb: { x: -100, y: -100, w: 800, h: 900 }, ops: initOps(p), sel: null, mode: null, k: 1.5, fontPx: 13,
}));
/** Путь знака проёма из разметки. */
const pathOf = (svg: string, key: string): string => new RegExp(`data-op="${key}"[\\s\\S]*?<path[^>]*? d="([^"]+)"`).exec(svg)![1]!;
const segments = (d: string): [Pt, Pt][] => [...d.matchAll(/M([-\d.]+) ([-\d.]+)L([-\d.]+) ([-\d.]+)/g)]
  .map((m) => [[Number(m[1]), Number(m[2])], [Number(m[3]), Number(m[4])]]);

describe("результат /try и страница «этажи»", () => {
  const P = panel([
    door("d1", [200, 0], 80, { swing: { n: [0, 1], h: [160, 0] } }),
    door("d2", [600, 200], 90, { swing: { n: [-1, 0], h: [600, 245] } }),
    door("d3", [150, 550], 70, { swing: { n: [-0.7071, 0.7071] } }),                     // косая стена, сторона есть, петли нет
    door("d4", [450, 0], 140, { swing: { n: [0, 1] } }),                                 // шире порога — две створки
  ]);
  const svg = render(P);

  it("в путях дверей нет дуги — только отрезки", () => {
    for (const key of ["d1", "d2", "d3", "d4"]) {
      const d = pathOf(svg, key);
      expect(d).not.toMatch(/[Aa]/);
      expect(d.replace(/M[-\d.]+ [-\d.]+L[-\d.]+ [-\d.]+/g, "")).toBe("");
    }
  });

  it("одна дверь: от петли, под 30° ±1°, длиной в проём, в сторону открывания", () => {
    const [[h, e]] = segments(pathOf(svg, "d1")) as [[Pt, Pt]];
    expect(h).toEqual([160, 0]);
    const m = measure(h, e, [240, 0], [0, 1]);
    angleOk(m.deg);
    expect(m.len).toBeCloseTo(80, 0);
    expect(m.side).toBe(1);
    const [[h2, e2]] = segments(pathOf(svg, "d2")) as [[Pt, Pt]];
    expect(h2).toEqual([600, 245]);                                                       // петля у дальнего конца
    const m2 = measure(h2, e2, [600, 155], [-1, 0]);
    angleOk(m2.deg);
    expect(m2.len).toBeCloseTo(90, 0);
    expect(m2.side).toBe(1);
  });

  it("косая стена, сторона без петли — тоже 30° к стене", () => {
    const [[h, e]] = segments(pathOf(svg, "d3")) as [[Pt, Pt]];
    const u: Pt = [Math.SQRT1_2, Math.SQRT1_2], far: Pt = [h[0] + u[0] * 70, h[1] + u[1] * 70];
    const m = measure(h, e, far, [1, 1]);
    angleOk(m.deg);
    expect(m.len).toBeCloseTo(70, 0);
  });

  it("двустворчатая — два полотна по 30° от обоих концов, по половине проёма", () => {
    const L = segments(pathOf(svg, "d4"));
    expect(L).toHaveLength(2);
    expect(L.map(([h]) => h[0]).sort((a, b) => a - b)).toEqual([380, 520]);
    for (const [h, e] of L) {
      const m = measure(h, e, [450, 0], [0, 1]);
      angleOk(m.deg);
      expect(m.len).toBeCloseTo(70, 0);
      expect(m.side).toBe(1);
    }
  });

  it("`leaves: 2` с листа доходит до рисунка и при ширине ниже порога", () => {
    const bundle = { trial: { panels: [{ id: "p0", rooms: [{ id: "p0-r0", src_id: "r0", name: "К", contour: [[0, 0], [600, 0], [600, 400], [0, 400]] }],
      openings: [{ kind: "door", c: [200, 0], widthCm: 110, exterior: true, leaves: 2 }] }] } };
    const facts = planFacts(JSON.stringify({ units: "cm", levels: [{ walls: [{ from: [0, 0], to: [600, 0], kind: "exterior" }], rooms: [] }] }));
    const [p] = ownerPanels(bundle, facts);
    expect(p!.openings[0]!.leaves).toBe(2);
    expect(initOps(p!)[0]!.leaves).toBe(2);
    expect(segments(pathOf(render(p!), "s0"))).toHaveLength(2);
  });

  it("окно и проход — как были; ширина и место проёма в данных не меняются", () => {
    const p = panel([{ key: "w1", kind: "window", c: [200, 0], widthCm: 120, exterior: true }, { key: "g1", kind: "opening", c: [600, 200], widthCm: 90, exterior: false },
      door("d1", [450, 0], 80)]);
    const s = render(p);
    expect(segments(pathOf(s, "w1"))).toHaveLength(4);
    expect(segments(pathOf(s, "g1"))).toHaveLength(2);
    expect(initOps(p).find((o) => o.key === "d1")).toMatchObject({ t: 450, w: 80, wall: 0 });
  });

  it("угол — настройка plan-editor.json, порог двустворчатой — тот же, что у 3D и тура", () => {
    expect(DOOR_LEAF_DEG).toBe(PLAN_EDITOR.door_leaf_deg);
    expect(PLAN_EDITOR.door_leaf_deg).toBe(30);
    expect(DOUBLE_DOOR_CM).toBe(TRIAL_ROOM.double_door_min_cm);
    expect(html).toContain(`const TR_DOOR_MAX=${DOUBLE_DOOR_CM},`);
    expect(html).toContain(`door_leaf_deg:${PLAN_EDITOR.door_leaf_deg}};`);
    const G = geo(walls[0]!), o = { t: 200, w: 80, swing: { side: 1 as const, hinge: "a" as const } };
    const [[h, e]] = doorLeaves(G, o, [300, 200], 45) as [[Pt, Pt]];
    expect(measure(h, e, [240, 0], [0, 1]).deg).toBeCloseTo(45, 5);
  });
});

describe("тур: план квартиры и окно комнаты", () => {
  const cut = (n: string) => {
    const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
    if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
    return html.slice(a, b);
  };
  type Out = { kind: string; pts: Pt[] };
  type Api = { trOpeningsOf: (p: unknown, rs: unknown, noSwing?: string) => Out[]; trLeaves: (o: Out) => [Pt, Pt, Pt][]; trLeafSeg: (o: Out, l: [Pt, Pt, Pt], deg: number) => [Pt, Pt] };
  const api = new Function(`${cut("TRLEAF")}\n${cut("TROPEN")}\nreturn {trOpeningsOf, trLeaves, trLeafSeg};`)() as Api;
  const RS = [{ id: "a", kind: "living", areaM2: 16, bbox: { x: 0, y: 0, w: 400, d: 400 } }, { id: "b", kind: "living", areaM2: 12, bbox: { x: 0, y: 400, w: 400, d: 300 } }];
  const open = (o: Record<string, unknown>, noSwing?: string) => api.trOpeningsOf({ openings: [{ kind: "door", c: [200, 400], widthCm: 80, arc: true, swing: { n: [0, 1] }, ...o }] }, RS, noSwing)[0]!;

  it("дверь без стороны (или вектор вдоль стены): по умолчанию полотно в меньшую комнату; «proyom» — без полотна", () => {
    for (const o of [{ swing: undefined }, { swing: { n: [1, 0] } }, { swing: undefined, widthCm: 140 }, { swing: undefined, leaves: 2 }]) {
      const out = open(o, "proyom");
      expect(out.kind).toBe("door");
      expect(out.pts).toHaveLength(2);
      expect(api.trLeaves(out)).toHaveLength(0);
    }
    expect(api.trLeaves(open({ swing: undefined }, "po_pravilu"))).toHaveLength(1);
    const [leaf] = api.trLeaves(open({ swing: undefined }));
    expect(leaf![1][1]).toBeGreaterThan(400);   // комната «b» (12 м²) меньше «a» (16 м²) и лежит ниже стены
    expect(html).toContain("trOpeningsOf(p,rs,(window.__TOUR_EDITOR||{}).bez_otkryvaniya)");
  });

  it.each([[80, 1, 80], [110, 1, 110], [140, 2, 70]])("дверь %i см: полотен %i по %i см под 30° в сторону открывания", (widthCm, n, len) => {
    const o = open({ widthCm }), [a, b] = o.pts as [Pt, Pt], L = api.trLeaves(o);
    expect(L).toHaveLength(n);
    for (const leaf of L) {
      const [H, T, F] = leaf, [h, e] = api.trLeafSeg(o, leaf, 30);
      expect(h).toEqual(H);
      const m = measure(h, e, F, [T[0] - H[0], T[1] - H[1]]);
      angleOk(m.deg);
      expect(m.len).toBeCloseTo(len, 5);
      expect(m.side).toBe(1);
    }
    expect(Math.hypot(b[0] - a[0], b[1] - a[1])).toBeCloseTo(widthCm, 5);
  });

  it("план тура рисует двери только отрезком — дуги нет", () => {
    const body = html.slice(html.indexOf("\nfunction flatPlan(){"), html.indexOf("\nfunction planRoomMap(){"));
    const doors = body.slice(body.indexOf("if(o.kind!=='door')return;"), body.indexOf("LB.forEach"));
    expect(doors).toContain("trLeafSeg(o,leaf,tredLim(window).door_leaf_deg)");
    expect(doors).not.toContain("el('path'");
  });

  const fn = (name: string) => {
    const a = html.indexOf(`\nfunction ${name}(`), b = html.indexOf("\n}\n", a);
    expect(a).toBeGreaterThan(0);
    return html.slice(a, b + 3);
  };
  const swingLeaf = new Function(
    `const X=v=>v, Y=v=>v, tredLim=()=>({door_leaf_deg:30}), window={}, wallSeg=(w,f,l)=>({x1:f,y1:0,x2:f+l,y2:0});\n${fn("doorGeom")}${fn("swingLeaf")}return swingLeaf;`,
  )() as (o: Record<string, unknown>) => string;
  const parse = (d: string): [Pt, Pt][] => [...d.matchAll(/M ([-\d.]+) ([-\d.]+) L ([-\d.]+) ([-\d.]+)/g)]
    .map((m) => [[Number(m[1]), Number(m[2])], [Number(m[3]), Number(m[4])]]);

  it("окно комнаты на /try: тот же знак — без дуги, двустворчатая двумя полотнами; /demo не тронуто", () => {
    const base = { wall: "south", offset_cm: 100, width_cm: 80 };
    for (const [o, hinge, closed, side] of [[base, 100, 180, 1], [{ ...base, hinge: "end", into: false }, 180, 100, -1]] as const) {
      const d = swingLeaf(o);
      expect(d).not.toContain("A");
      const [[h, e]] = parse(d) as [[Pt, Pt]];
      expect(h).toEqual([hinge, 0]);
      const m = measure(h, e, [closed, 0], [0, side]);
      angleOk(m.deg);
      expect(m.len).toBeCloseTo(80, 5);
      expect(m.side).toBe(1);
    }
    const two = parse(swingLeaf({ ...base, width_cm: 140, swing_cm: 70 }));
    expect(two.map(([h]) => h[0])).toEqual([100, 240]);
    for (const [h, e] of two) { const m = measure(h, e, [170, 0], [0, 1]); angleOk(m.deg); expect(m.len).toBeCloseTo(70, 5); }
    expect(html).toContain("if(o.kind==='door'&&!no)stage.appendChild(TRIAL()?el('path',{d:swingLeaf(trDverVid(o))");
    expect(fn("swing")).toContain(" A ${r*S}");
  });
});

describe("дверь без стороны открывания (T-20261208-16, /3: по умолчанию — внутрь)", () => {
  const P = panel([door("bez", [200, 0], 80), door("storona", [450, 0], 80, { swing: { n: [0, 1] } }), { key: "g1", kind: "opening", c: [600, 200], widthCm: 80, exterior: false }]);
  const svg = render(P);

  it("нет стороны — по умолчанию полотно есть (T-20261208-16/3), место проёма не меняется", () => {
    expect(svg).toMatch(/data-op="bez"[\s\S]*?data-leaves="1"/);
    expect(initOps(P).find((o) => o.key === "bez")).toMatchObject({ t: 200, w: 80, wall: 0 });
  });

  it("сторона есть, петли нет — полотно по стороне", () => {
    const [[h, e]] = segments(pathOf(svg, "storona")) as [[Pt, Pt]];
    const m = measure(h, e, [490, 0], [0, 1]);
    angleOk(m.deg);
    expect(m.side).toBe(1);
  });

  it("настройка: «vnutr» по умолчанию; «proyom» — без полотна, кроме двери, добавленной человеком", () => {
    expect(PLAN_EDITOR.bez_otkryvaniya).toBe("vnutr");
    const G = geo(walls[0]!), o = { t: 200, w: 80, orig: { wall: 0, t: 200, w: 80 } };
    expect(doorLeaves(G, o, [300, 200])).toHaveLength(1);
    expect(doorLeaves(G, o, [300, 200], DOOR_LEAF_DEG, "proyom")).toHaveLength(0);
    expect(doorLeaves(G, o, [300, 200], DOOR_LEAF_DEG, "po_pravilu")).toHaveLength(1);
    expect(doorLeaves(G, { ...o, orig: null }, [300, 200], DOOR_LEAF_DEG, "proyom")).toHaveLength(1);
    expect(injectTour("<html><head></head><body></body></html>", "a".repeat(22), 1)).toContain('"bez_otkryvaniya":"vnutr"');
  });
});

describe("окно комнаты тура: дверь с признаком `bez_storony` — проём без полотна (T-20261208-16/2)", () => {
  const src = html.slice(html.indexOf("\nfunction trNoLeaf("), html.indexOf("\n", html.indexOf("\nfunction trNoLeaf(") + 1));
  const make = (editor: unknown) => new Function("window", `${src}\nreturn trNoLeaf;`)({ __TOUR_EDITOR: editor }) as (o: Record<string, unknown>) => boolean;

  it("без полотна — только «proyom» и дверь с признаком", () => {
    const f = make({ bez_otkryvaniya: "proyom" });
    expect(f({ kind: "door", bez_storony: true })).toBe(true);
    expect(f({ kind: "door" })).toBe(false);
    expect(f({ kind: "window", bez_storony: true })).toBe(false);
    expect(make({ bez_otkryvaniya: "po_pravilu" })({ kind: "door", bez_storony: true })).toBe(false);
    expect(make(undefined)({ kind: "door", bez_storony: true })).toBe(false);
  });

  it("рисунок спрашивает признак, зоны открывания для расстановки — нет", () => {
    expect(html).toContain("no=trNoLeaf(o);");
    expect(html).toContain("const gap=o.kind==='opening'||trNoLeaf(o);");
    for (const name of ["doorBox", "vwDoorPolys", "doorGeom"]) {
      const a = html.indexOf(`\nfunction ${name}(`);
      expect(a).toBeGreaterThan(0);
      expect(html.slice(a, html.indexOf("\n}", a) + 2)).not.toContain("bez_storony");
    }
  });
});
