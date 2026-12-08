import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { vnutrRule, vnutrSide, type SideInfo } from "@/lib/trial/door-side";
import { planForWalk } from "@/lib/trial/plan-current";
import { DOOR_NO_SWING, doorLeaves, geo } from "@/lib/trial/plan-edit";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";

// T-20261208-16/3 (владелец TG 4627): у двери без стороны открывания полотно — внутрь комнаты. Только вид.
const root = path.resolve(__dirname, "../..");
const html = readFileSync(path.join(root, "tools/scout/flat215-demo/index.html"), "utf8");
const CASES = (JSON.parse(readFileSync(path.join(root, "tests/fixtures/dveri-vnutr.json"), "utf8")) as
  { cases: { what: string; a: [string, number] | null; b: [string, number] | null; want: number }[] }).cases;
const info = (x: [string, number] | null): SideInfo => (x ? { name: x[0], area: x[1] } : null);
const fn = (name: string) => {
  const a = html.indexOf(`\nfunction ${name}(`);
  return html.slice(a, html.indexOf("\n}", a) + 2);
};

describe("сторона двери без стороны — одно правило", () => {
  it("настройка по умолчанию — «vnutr»", () => expect(DOOR_NO_SWING).toBe("vnutr"));

  it.each(CASES)("TS: $what", (c) => expect(vnutrRule(info(c.a), info(c.b))).toBe(c.want));

  it("страница тура: те же ответы и те же слова", () => {
    const words = /const TR_VNUTR=\{[^\n]*\};/.exec(html)![0];
    const rule = new Function(`${words}\n${fn("trVnutr")}\nreturn {trVnutr, TR_VNUTR};`)() as
      { trVnutr: (a: unknown, b: unknown) => number; TR_VNUTR: Record<string, RegExp> };
    for (const k of ["balkon", "mokrye", "prohodnye"] as const) expect(rule.TR_VNUTR[k]!.source).toBe(new RegExp(PLAN_EDITOR.vnutr_imena[k]).source);
    const side = (x: [string, number] | null) => (x ? { r: { name: x[0] }, a: x[1] } : null);
    for (const c of CASES) expect([c.what, rule.trVnutr(side(c.a), side(c.b))]).toEqual([c.what, c.want]);
  });
});

// спальня слева (x 0…300), коридор справа (x 300…500), стена x = 300, дверь на ней
const rooms = [{ name: "Спальня", contour: [[0, 0], [295, 0], [295, 400], [0, 400]] as [number, number][] },
  { name: "Коридор", contour: [[305, 0], [500, 0], [500, 400], [305, 400]] as [number, number][] }];

describe("2D и 3D: полотно в спальню", () => {
  const g = geo({ a: [300, 0], b: [300, 400], thick: 10, exterior: false } as unknown as Parameters<typeof geo>[0]);

  it("2D: конец полотна в спальне; «proyom» — без полотна", () => {
    const door = { t: 200, w: 80, orig: {} };
    const [leaf] = doorLeaves(g, door, [250, 200], 30, "vnutr", rooms);
    expect(leaf![1][0]).toBeLessThan(300);
    expect(doorLeaves(g, door, [250, 200], 30, "proyom", rooms)).toEqual([]);
    expect(vnutrSide([300, 200], g.n, rooms)).not.toBeNull();
  });

  it("2D: сторона от нейросети главнее правила", () => {
    const toHall = (g.n[0] > 0 ? 1 : -1) as 1 | -1;
    const [leaf] = doorLeaves(g, { t: 200, w: 80, orig: {}, swing: { side: toHall } }, [250, 200], 30, "vnutr", rooms);
    expect(leaf![1][0]).toBeGreaterThan(300);
  });

  const plan = {
    version: "plan.v1", units: "m", levels: [{ id: "l", walls: [{ id: "w", from: [3, 0], to: [3, 4] }],
      openings: [{ id: "d", wall: "w", type: "door", offset: 1.6, width: 0.8 }, { id: "d2", wall: "w", type: "door", offset: 0.2, width: 0.8, opens_to: "left" },
        { id: "o", wall: "w", type: "window", offset: 3, width: 0.5 }],
      rooms: rooms.map((r) => ({ name: r.name, polygon: r.contour.map(([x, y]) => [x / 100, y / 100]) })) }],
  };

  it("3D: переходник пишет сторону только двери без неё; стена сверху вниз — «right» это −x, в спальню", () => {
    const out = JSON.parse(planForWalk(JSON.stringify(plan), null, "ru", "План квартиры")) as typeof plan;
    const [d, d2, o] = out.levels[0]!.openings as Record<string, unknown>[];
    expect(d!.opens_to).toBe("right");
    expect(d2!.opens_to).toBe("left");
    expect(o).toEqual(plan.levels[0]!.openings[2]);
  });
});
