import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z58 (владелец TG 7067/7068/7072, лист z47-001): «Исправить» не должно менять толщину стен и окон, длину стены лоджии и сторону открывания двери.
// Режим правки рисует ту же геометрию, что просмотр; меняется только то, что человек правит (его проёмы — `troTouched`).
// Живая сверка: снимок атрибутов SVG до и после входа в «Исправить» на z47-001 — стены, окна, створки совпали (кадры в `remlab-logs/…/kadry/z58/`).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};
const fn = (name: string) => cut(`function ${name}(`, "\n}\n") + "\n}";
const run = <T>(src: string, stubs: Record<string, unknown>): T =>
  new Function(...Object.keys(stubs), src)(...Object.values(stubs)) as T;

const SWING = { n: [0, 1], h: [10, 20] };
const door = { kind: "door", c: [100, 50], widthCm: 80, key: "d1", arc: true, swing: SWING, leaves: 2 };

describe("Z58: рабочая копия проёмов правки несёт факты листа", () => {
  it("troInit запоминает сторону открывания (swing) и число створок (leaves)", () => {
    const TRO: Record<string, any> = {};
    run<void>(`${fn("troInit")}\ntroInit();`, {
      TRO, TR_WALL_NEAR: 40, troPanels: () => [{ id: "p1", openings: [door] }], troEdge: () => ({ d: 0, s: 10, L: 300 }),
    });
    const op = TRO.ops["p1|d1"];
    expect(op.swing).toEqual(SWING);
    expect(op.leaves).toBe(2);
    expect(op.arc).toBe(true);
  });

  it("troLayoutOps отдаёт их рисунку: иначе створка рисуется по запасному правилу и встаёт другой стороной", () => {
    let seen: any[] = [];
    run<void>(`${fn("troLayoutOps")}\ntroLayoutOps();`, {
      TRO: { ops: { "p1|d1": { panel: "p1", key: "d1", kind: "door", w: 80, exterior: false, removed: false, touched: false, c0: [100, 50], arc: true, swing: SWING, leaves: 2 } } },
      D: { trial: { panels: [] } }, troC: (op: any) => op.c0, troPanels: () => [{ id: "p1" }],
      trPlanLayout: (pn: any[]) => { seen = pn[0].openings; return { ops: [] }; },
    });
    expect(seen).toHaveLength(1);
    expect(seen[0].swing).toEqual(SWING);
    expect(seen[0].leaves).toBe(2);
  });
});

describe("Z58: стены в правке — те же полосы и та же толщина, что в просмотре", () => {
  const strip = cut("const SW=TRIAL()&&", "\n");
  it("полосы стен `trWalls` не зависят от режима правки", () => {
    const sw = strip.slice(0, strip.indexOf(", SWO="));
    expect(sw).not.toContain("TRO_ON");
    expect(sw).toContain("P.trWalls");
  });
  it("подоконная полоса светлая и в правке; стеной красится лишь у тронутых проёмов (SWO)", () => {
    expect(strip).toContain("SWO=TRO_ON&&troTouched().length>0");
    const w = cut("'fill-rule':'evenodd'", "'data-tr-wall'");
    expect(w).toContain("fill:w.win&&!SWO?'#DCEAF6':'#585E58'");
    expect(w).toContain("stroke:w.win&&!SWO?'#3A3F3B':'none'");
  });
});
