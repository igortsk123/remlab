import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// РАМКА 2D-ПЛАНА ТУРА (T-20261208-05): дуга двери, открывающейся наружу (вход — всегда наружу), выходит за контур квартиры — рамка по одним
// стенам срезала её краем рисунка (живые задания 08.12: e012 — вход сверху, krasnodar-11831559 — снизу; у 047-msk вход
// справа — на широком экране его спасало пустое поле сбоку). Этажи этих трёх заданий — `fixtures/trial-plan-ramka.json`; функции берём
// прямо из страницы.
type Pt = [number, number];
type Room = { x: number; y: number; w: number; d: number };
type Door = { kind: string; pts: Pt[] };
type Plan = { rooms: Room[]; labels: { x: number; y: number; t: string }[]; contour?: Pt[] };
type Box = { x: number; y: number; w: number; h: number };
type Panel = { id: string; rooms: unknown[]; openings: { kind: string; c: Pt }[] };
type Api = {
  trPlanLayout: (PN: Panel[]) => Plan & { ops: Door[] };
  trLeaves: (o: Door) => [Pt, Pt, Pt][];
  trPlanFrame: (P: Plan, doors: Door[], pad: number, em: (t: string) => number) => Box;
};
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (n: string) => {
  const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return html.slice(a, b);
};
const api = new Function(
  `const TR_EN=()=>false, trOutdoor=()=>false, window={__TOUR_EDITOR:{bez_otkryvaniya:'po_pravilu'}};\n${["TRLEAF", "TROPEN", "TRLAYOUT", "TRFRAME"].map(cut).join("\n")}\nreturn {trPlanLayout, trLeaves, trPlanFrame};`,
)() as Api;
// в данных этих планов сторон открывания нет — рамка проверяется на створках по запасному правилу (по умолчанию такие двери — проём, T-20261208-16)
const DATA = JSON.parse(readFileSync("tests/unit/fixtures/trial-plan-ramka.json", "utf8")) as Record<string, Panel[]>;

const PAD = 0.5;
const em = (t: string) => t.length * 0.6;
const layout = (name: string, panels: Panel[] = DATA[name]!) => api.trPlanLayout(panels);
const frame = (P: Plan, doors: Door[]) => api.trPlanFrame(P, doors, PAD, em);
// прежняя рамка — только по стенам комнат (у плана пробы контура и подписей одного этажа нет)
const byWalls = (P: Plan): Box => {
  const x0 = Math.min(...P.rooms.map((r) => r.x)), x1 = Math.max(...P.rooms.map((r) => r.x + r.w));
  const y0 = Math.min(...P.rooms.map((r) => r.y)), y1 = Math.max(...P.rooms.map((r) => r.y + r.d));
  return { x: x0 - PAD, y: y0 - PAD, w: x1 - x0 + 2 * PAD, h: y1 - y0 + 2 * PAD };
};
// точки дуг — своим расчётом (по углу вокруг петли), не функцией страницы
const arcPoints = (doors: Door[]): Pt[] => doors.filter((o) => o.kind === "door").flatMap((o) => api.trLeaves(o).flatMap(([H, T, F]) => {
  const r = Math.hypot(T[0] - H[0], T[1] - H[1]), a = Math.atan2(T[1] - H[1], T[0] - H[0]);
  let d = Math.atan2(F[1] - H[1], F[0] - H[0]) - a;
  d = Math.atan2(Math.sin(d), Math.cos(d));
  return Array.from({ length: 91 }, (_, k): Pt => [H[0] + r * Math.cos(a + (d * k) / 90), H[1] + r * Math.sin(a + (d * k) / 90)]);
}));
// наименьший запас от точки до края рамки, м (отрицательный — срезано)
const spare = (b: Box, pts: Pt[]) => Math.min(...pts.map(([x, y]) => Math.min(x - b.x, b.x + b.w - x, y - b.y, b.y + b.h - y)));

describe("рамка 2D-плана тура содержит дуги дверей", () => {
  const JOBS = [["e012", "сверху"], ["krasnodar-11831559", "снизу"], ["047-msk-14289476", "справа"]] as const;
  const edges = (b: Box) => ({ слева: -b.x, справа: b.x + b.w, сверху: -b.y, снизу: b.y + b.h });

  it.each(JOBS)("%s: вход наружу %s не срезан, вокруг поле, другие стороны не тронуты", (name, side) => {
    const P = layout(name), pts = arcPoints(P.ops), old = byWalls(P), now = frame(P, P.ops);
    expect(spare(old, pts)).toBeLessThan(-0.2); // дефект на этих данных есть: по стенам дуга вылезала
    expect(spare(now, pts)).toBeGreaterThan(PAD - 0.02);
    for (const [k, v] of Object.entries(edges(now))) {
      const was = edges(old)[k as keyof ReturnType<typeof edges>];
      if (k === side) expect(v - was).toBeGreaterThan(0.5);
      else expect(v).toBeCloseTo(was, 6);
    }
  });

  it.each(JOBS)("контроль: %s без входной двери (наружу больше ничего) — рамка прежняя", (name) => {
    const full = layout(name), old = byWalls(full);
    const inside = full.ops.filter((o) => spare(old, [...arcPoints([o]), o.pts[0]!]) > PAD - 0.02);
    expect(inside).toHaveLength(full.ops.length - 1);
    expect(inside.some((o) => o.kind === "door")).toBe(true);
    expect(frame(full, inside)).toEqual(old);
  });

  it("дверь наружу в любой стене, в том числе косой и двустворчатая — дуга внутри рамки", () => {
    const rooms: Room[] = [{ x: 0, y: 0, w: 4, d: 3 }];
    const leaf = (H: Pt, T: Pt, F: Pt): Door => ({ kind: "door", pts: [H, F, H, T, F] });
    const c = Math.SQRT1_2;
    const doors = [
      leaf([0, 1], [-0.9, 1], [0, 1.9]), // влево
      leaf([4, 1], [4.9, 1], [4, 1.9]), // вправо
      { kind: "door", pts: [[1, 0], [2.4, 0], [1, 0], [1, -0.7], [1.7, 0], [2.4, 0], [2.4, -0.7], [1.7, 0]] as Pt[] }, // две створки вверх
      leaf([4, 3], [4 - 0.9 * c, 3 + 0.9 * c], [4 + 0.9 * c, 3 + 0.9 * c]), // косая стена: дуга выступает дальше своих концов
    ];
    const b = frame({ rooms, labels: [] }, doors);
    expect(spare(b, arcPoints(doors))).toBeGreaterThan(PAD - 0.02);
    expect(b.y + b.h).toBeGreaterThan(3 + 0.9 + PAD - 0.02);
  });

  it("окно и проход рамку не двигают; длинная подпись этажа справа помещается", () => {
    const rooms: Room[] = [{ x: 0, y: 0.7, w: 2, d: 3 }];
    const other: Door[] = [{ kind: "window", pts: [[0, 1], [0, 2]] }, { kind: "gap", pts: [[2, 1], [2, 2]] }];
    expect(frame({ rooms, labels: [] }, other)).toEqual(byWalls({ rooms, labels: [] }));
    const t = "FIRST FLOOR PLAN", b = frame({ rooms, labels: [{ x: 0, y: 0.45, t }] }, []);
    expect(b.x + b.w).toBeGreaterThanOrEqual(em(t) * 0.36);
  });

  it("страница берёт viewBox плана из этой рамки", () => {
    const body = html.slice(html.indexOf("\nfunction flatPlan(){"), html.indexOf("\nfunction planRoomMap(){"));
    expect(body).toContain("const VB=trPlanFrame(P,OPS,"); // поле PAD или шире в правке рамкой (Z44R_OUT, 0a924fb4a)
    expect(body).toContain("svg.setAttribute('viewBox',`${VB.x} ${VB.y} ${VB.w} ${VB.h}`)");
  });
});
