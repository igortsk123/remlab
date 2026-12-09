import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { planForWalk } from "@/lib/trial/plan-current";
import { doorLeaves, geo } from "@/lib/trial/plan-edit";

// ВХОДНАЯ ДВЕРЬ — НАРУЖУ, СТОРОНУ ОТ НЕЙРОСЕТИ НЕ МЕНЯЕМ (T-20261209-05, П1.257; владелец TG 4248/4252).
// Запасное правило для двери БЕЗ стороны (`bez_otkryvaniya: vnutr`): комната лишь с одной стороны стены (вход в квартиру) — полотно из квартиры,
// межкомнатная — в меньшую/нужную комнату, балконная — в квартиру. Заданная нейросетью сторона (`swing`, `opens_to`) НЕ трогается ни у входной,
// ни у межкомнатной. Одно правило в трёх местах: 2D этажей (`doorLeaves`), 3D-бродилка (`planForWalk`), страница тура (`trOpeningsOf`).
type Pt = [number, number];
const room = (name: string, x0: number, x1: number) => ({ name, contour: [[x0, 0], [x1, 0], [x1, 400], [x0, 400]] as Pt[] });
const SPALNYA = room("Спальня", 0, 295), KORIDOR = room("Коридор", 305, 500), BALKON = room("Балкон", 305, 400);

describe("2D этажей: doorLeaves", () => {
  const g = geo({ a: [300, 0], b: [300, 400], thick: 10, exterior: false } as unknown as Parameters<typeof geo>[0]);
  const toRoom = (g.n[0] > 0 ? -1 : 1) as 1 | -1;                  // вдоль нормали в сторону спальни (−x)
  const x = (o: object, rooms: typeof SPALNYA[]) => doorLeaves(g, { t: 200, w: 80, orig: {}, ...o }, [250, 200], 30, "vnutr", rooms)[0]![1][0];

  it("без стороны: входная (комната лишь с одной стороны) — наружу, из квартиры (+x)", () => expect(x({}, [SPALNYA])).toBeGreaterThan(300));
  it("без стороны: межкомнатная — в комнату (спальня, −x)", () => expect(x({}, [SPALNYA, KORIDOR])).toBeLessThan(300));
  it("без стороны: балконная — в комнату, а не на балкон", () => expect(x({}, [SPALNYA, BALKON])).toBeLessThan(300));
  it("сторона от нейросети не меняется: входная внутрь — внутрь, входная наружу — наружу", () => {
    expect(x({ swing: { side: toRoom } }, [SPALNYA])).toBeLessThan(300);
    expect(x({ swing: { side: -toRoom } }, [SPALNYA])).toBeGreaterThan(300);
  });
  it("сторона от нейросети не меняется: межкомнатная и балконная", () => {
    expect(x({ swing: { side: -toRoom } }, [SPALNYA, KORIDOR])).toBeGreaterThan(300);
    expect(x({ swing: { side: toRoom } }, [SPALNYA, KORIDOR])).toBeLessThan(300);
    expect(x({ swing: { side: -toRoom } }, [SPALNYA, BALKON])).toBeGreaterThan(300);
  });
});

describe("3D-бродилка: planForWalk пишет opens_to только двери без стороны", () => {
  const plan = (rooms: typeof SPALNYA[], opensTo?: string) => ({
    version: "plan.v1", units: "m", levels: [{ id: "l", walls: [{ id: "w", from: [3, 0], to: [3, 4] }],
      openings: [{ id: "d", wall: "w", type: "door", offset: 1.6, width: 0.8, ...(opensTo ? { opens_to: opensTo } : {}) }],
      rooms: rooms.map((r) => ({ name: r.name, polygon: r.contour.map(([px, py]) => [px / 100, py / 100]) })) }],
  });
  // стена сверху вниз: «right» — это −x (в спальню), «left» — +x (наружу/в коридор)
  const opens = (rooms: typeof SPALNYA[], o?: string) =>
    ((JSON.parse(planForWalk(JSON.stringify(plan(rooms, o)), null, "ru", "План квартиры")) as ReturnType<typeof plan>).levels[0]!.openings[0] as { opens_to?: string }).opens_to;

  it("без стороны: входная — наружу (left), межкомнатная — в спальню (right), балконная — в спальню (right)", () => {
    expect(opens([SPALNYA])).toBe("left");
    expect(opens([SPALNYA, KORIDOR])).toBe("right");
    expect(opens([SPALNYA, BALKON])).toBe("right");
  });
  it("сторона от нейросети не меняется — ни у входной, ни у межкомнатной, ни у балконной", () => {
    for (const rooms of [[SPALNYA], [SPALNYA, KORIDOR], [SPALNYA, BALKON]]) for (const o of ["left", "right"]) expect([rooms.length, o, opens(rooms, o)]).toEqual([rooms.length, o, o]);
  });
});

describe("страница тура: trOpeningsOf", () => {
  const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
  const cut = (n: string) => html.slice(html.indexOf(`// ${n} START`), html.indexOf(`// ${n} END`));
  type Out = { kind: string; pts: Pt[] };
  const api = new Function(`${cut("TRLEAF")}\n${cut("TROPEN")}\nreturn {trOpeningsOf, trLeaves};`)() as
    { trOpeningsOf: (p: unknown, rs: unknown, noSwing?: string) => Out[]; trLeaves: (o: Out) => [Pt, Pt, Pt][] };
  // комната «a» сверху (y 0…400), под ней — соседняя «b» (y 400…700) или никого; дверь на стене y = 400
  const A = { id: "a", name: "Спальня", areaM2: 16, bbox: { x: 0, y: 0, w: 400, d: 400 } };
  const B = (name: string) => ({ id: "b", name, areaM2: 12, bbox: { x: 0, y: 400, w: 400, d: 300 } });
  // y конца полотна: > 400 — полотно уходит вниз (из «a»), < 400 — в «a»
  const y = (rs: unknown[], swing?: { n: Pt }) =>
    api.trLeaves(api.trOpeningsOf({ openings: [{ kind: "door", c: [200, 400], widthCm: 80, arc: true, swing }] }, rs, "vnutr")[0]!)[0]![1][1];

  it("без стороны: входная (комната лишь с одной стороны) — наружу; межкомнатная — в меньшую; балконная — в комнату", () => {
    expect(y([A])).toBeGreaterThan(400);
    expect(y([A, B("Кухня")])).toBeGreaterThan(400);
    expect(y([A, B("Балкон")])).toBeLessThan(400);
  });
  it("сторона от нейросети не меняется: входная и межкомнатная, в обе стороны", () => {
    for (const rs of [[A], [A, B("Кухня")], [A, B("Балкон")]]) {
      expect(y(rs, { n: [0, 1] })).toBeGreaterThan(400);
      expect(y(rs, { n: [0, -1] })).toBeLessThan(400);
    }
  });
});
