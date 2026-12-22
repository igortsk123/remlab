import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import { editorLimits } from "@/lib/trial/tour-page";
import { splitContour, type Pt } from "@/lib/trial/plan-edit";

// Z44 К9 · РАЗРЕЗ КОМНАТЫ НОВОЙ СТЕНОЙ на странице: `trSplit` (блок `TRED PURE` в index.html) — порт `splitContour`; тест гоняет настоящий код страницы
// и сверяет его с серверной функцией на одних и тех же входах (контур, линия, проёмы) — коды отказов и части должны совпасть.
const html = readFileSync(process.env.REDAKTOR_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const NAMES = ["TRED_DEF", "TRED", "tredLim", "trSplit", "trEndSnap"];
function load(win: Record<string, unknown> = {}) {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  if (!head) return {} as Record<string, any>;
  const body = `${head}\n;return {${NAMES.map((n) => `${n}: typeof ${n}==='undefined'?undefined:${n}`).join(",")}};`;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  return new Function("window", body)(win) as Record<string, any>;
}
const P = load({ __TOUR_EDITOR: editorLimits() });
const rect = (x0: number, y0: number, x1: number, y1: number): Pt[] => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const L_SHAPE: Pt[] = [[0, 0], [600, 0], [600, 200], [300, 200], [300, 400], [0, 400]];
type Line = [Pt, Pt];
const CASES: { name: string; c: Pt[]; line: Line; ops?: { c: Pt; widthCm: number }[] }[] = [
  { name: "по ширине, концы на стенах", c: rect(0, 0, 400, 300), line: [[200, 0], [200, 300]] },
  { name: "конец у угла — липнет к вершине", c: rect(0, 0, 400, 300), line: [[2, 0], [200, 300]] },
  { name: "конец в воздухе", c: rect(0, 0, 400, 300), line: [[200, 50], [200, 250]] },
  { name: "оба конца на одной стене", c: rect(0, 0, 400, 300), line: [[100, 0], [300, 0]] },
  { name: "часть уже 50 см", c: rect(0, 0, 400, 300), line: [[30, 0], [30, 300]] },
  { name: "проём на линии", c: rect(0, 0, 400, 300), line: [[200, 0], [200, 300]], ops: [{ c: [200, 0], widthCm: 80 }] },
  { name: "проём в 50 см от линии", c: rect(0, 0, 400, 300), line: [[250, 0], [250, 300]], ops: [{ c: [200, 0], widthCm: 80 }] },
  { name: "диагональ", c: rect(0, 0, 400, 300), line: [[0, 0], [400, 300]] },
  { name: "Г-образная: хорда через вырез", c: L_SHAPE, line: [[0, 200], [600, 200]] },
  { name: "Г-образная: поперёк длинной части", c: L_SHAPE, line: [[450, 0], [450, 200]] },
  { name: "Г-образная: от внутреннего угла", c: L_SHAPE, line: [[300, 200], [300, 0]] },
  { name: "нет контура", c: [], line: [[0, 0], [10, 10]] },
];

describe("К9 · страница и сервер режут комнату одинаково", () => {
  it("числа страницы = plan-editor.json (допуск конца 3 см, толщина новой стены 12 см)", () => {
    for (const k of ["split_end_tol_cm", "split_wall_cm"] as const) {
      expect(P.TRED_DEF?.[k], k).toBe(PLAN_EDITOR[k]);
      expect(P.TRED?.[k], k).toBe(PLAN_EDITOR[k]);
    }
  });
  for (const k of CASES) {
    it(k.name, () => {
      const want = splitContour(k.c, k.line, { openings: k.ops });
      const got = P.trSplit(k.c, k.line, P.TRED, k.ops ?? []);
      expect(got.ok).toBe(want.ok);
      if (!want.ok) expect(got.error).toBe(want.error);
      else {
        expect(got.a).toEqual(want.a);
        expect(got.b).toEqual(want.b);
        expect(got.line).toEqual(want.line);
        expect(got.areaA).toBeCloseTo(want.areaA, 6);
        expect(got.areaB).toBeCloseTo(want.areaB, 6);
        expect(got.areaA + got.areaB).toBeCloseTo(k.c.length ? Math.abs(k.c.reduce((s, p, i) => s + p[0] * k.c[(i + 1) % k.c.length]![1] - k.c[(i + 1) % k.c.length]![0] * p[1], 0)) / 2 : 0, 6);
      }
    });
  }
});
