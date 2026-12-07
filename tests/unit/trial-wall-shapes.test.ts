// T-20261207-30 (Ч5, владелец TG 4405): стены 2D без зубцов на изломах и без дыр в углах — lib/trial/wall-shapes.ts.
import { describe, expect, it } from "vitest";
import { geo, type Pt } from "@/lib/trial/plan-edit";
import { wallShapes } from "@/lib/trial/wall-shapes";

const wall = (a: Pt, b: Pt, t = 40) => geo({ a, b, t, exterior: true });

/** Закрашена ли точка: nonzero по всем многоугольникам сразу — как рисует один `<path>`. */
function painted(polys: Pt[][], p: Pt): boolean {
  let turn = 0;
  for (const poly of polys) {
    poly.forEach((a, i) => {
      const b = poly[(i + 1) % poly.length]!;
      const side = (b[0] - a[0]) * (p[1] - a[1]) - (b[1] - a[1]) * (p[0] - a[0]);
      if (a[1] <= p[1] && b[1] > p[1] && side > 0) turn += 1;
      if (a[1] > p[1] && b[1] <= p[1] && side < 0) turn -= 1;
    });
  }
  return turn !== 0;
}
const reach = (polys: Pt[][], k: 0 | 1, f: (...v: number[]) => number): number => f(...polys.flat().map((p) => p[k]));

describe("wallShapes", () => {
  it("прямой угол: квадрат угла закрашен целиком и не дальше внешних граней", () => {
    const s = wallShapes([wall([0, 0], [300, 0]), wall([0, 0], [0, 300])]);
    for (const p of [[-19, -18.5], [-18.5, -19], [-19, 19], [19, -19], [0.3, 0.2]] as Pt[]) expect(painted(s, p)).toBe(true);
    expect(reach(s, 0, Math.min)).toBeCloseTo(-20);
    expect(reach(s, 1, Math.min)).toBeCloseTo(-20);
  });

  it("излом 135° (эркер): внешние грани сходятся в одну точку, зубца за ними нет", () => {
    const k = Math.SQRT1_2;
    const s = wallShapes([wall([-300, 0], [0, 0]), wall([0, 0], [300 * k, 300 * k])]);
    const tip = 20 * Math.tan(Math.PI / 8);                                  // пересечение граней y = −20 и (x − y)·k = 20
    expect(painted(s, [tip - 0.5, -19.5])).toBe(true);
    expect(painted(s, [tip + 1.5, -19.5])).toBe(false);                      // за косой гранью — пусто
    expect(painted(s, [0, -20.5])).toBe(false);                              // за прямой гранью — пусто
    expect(reach(s, 1, Math.min)).toBeCloseTo(-20);
    // сюда выступали прежние квадратные торцы
    expect(painted(s, [19, -19])).toBe(false);
    expect(painted(s, [0, -24])).toBe(false);
  });

  it("T-узел: перегородка не вылезает за дальнюю грань наружной стены, щели нет", () => {
    const s = wallShapes([wall([-300, 0], [0, 0], 20), wall([0, 0], [300, 0], 20), wall([0, 0], [0, 300], 40)]);
    expect(reach(s, 1, Math.min)).toBeCloseTo(-10);
    for (const p of [[0.3, 0.2], [0.3, 9], [0.3, 11], [-19, 5], [19, 5], [-0.3, -9]] as Pt[]) expect(painted(s, p)).toBe(true);
  });

  it("тупой стык толстой стены с тонкой: грани сходятся без ступенек снаружи и внутри", () => {
    const k = Math.SQRT1_2;
    const s = wallShapes([wall([0, 0], [300, 0], 30), wall([0, 0], [-300 * k, 300 * k], 10)]);
    expect(reach(s, 1, Math.min)).toBeCloseTo(-15);
    // грань тонкой — прямая (x + y)·k = ∓5: за ней со стороны толстой пусто и внутри, и снаружи угла
    for (const y of [-12, -8, 8, 12]) {
      expect(painted(s, [-5 / k - y - 0.6, y])).toBe(false);
      expect(painted(s, [5 / k - y + 0.6, y])).toBe(true);
    }
  });

  it("почти прямой стык разной толщины — ступенька у узла, а не длинный клин по толстой стене", () => {
    const s = wallShapes([wall([0, 0], [0, 160], 40), wall([0, 0], [2.2, -11.3], 20), wall([0, 0], [290, -3.5], 40)]);
    for (const y of [22, 30, 41]) expect(painted(s, [-18, y])).toBe(true);  // лист ufa-11672687: тут оставалась выемка
  });

  it("угол наружной стены с тонкой: клин по граням, без выступа толстой за тонкую", () => {
    const s = wallShapes([wall([0, 0], [300, 0], 40), wall([0, 0], [0, 300], 10)]);
    expect(reach(s, 0, Math.min)).toBeCloseTo(-5);
    expect(reach(s, 1, Math.min)).toBeCloseTo(-20);
    expect(painted(s, [-4, -19])).toBe(true);
  });

  it("свободный конец — как раньше (выступ на полтолщины); упёртый в середину стены — до её оси", () => {
    const s = wallShapes([wall([0, 0], [600, 0], 20), wall([300, 8], [300, 300], 40)]);
    expect(reach(s, 0, Math.min)).toBeCloseTo(-10);
    expect(reach(s, 0, Math.max)).toBeCloseTo(610);
    expect(reach(s, 1, Math.min)).toBeCloseTo(-10);                          // квадратный торец торчал бы за дальнюю грань (−12)
    expect(reach(s, 1, Math.max)).toBeCloseTo(320);
    expect(painted(s, [315, 9])).toBe(true);                                 // щели у упора нет
  });

  it("очень острый угол — скос, а не длинная игла", () => {
    const s = wallShapes([wall([0, 0], [300, 0]), wall([0, 0], [300, 60])]);
    expect(reach(s, 0, Math.min)).toBeGreaterThan(-61);
  });
});
