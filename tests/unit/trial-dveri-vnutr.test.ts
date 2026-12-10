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
    const rule = new Function("tredLim", "window", `${words}\n${fn("trVnutr")}\nreturn {trVnutr, TR_VNUTR};`)(() => PLAN_EDITOR, {}) as
      { trVnutr: (a: unknown, b: unknown) => number; TR_VNUTR: Record<string, RegExp> };
    for (const k of ["balkon", "mokrye", "prohodnye", "chulany"] as const) expect(rule.TR_VNUTR[k]!.source).toBe(new RegExp(PLAN_EDITOR.vnutr_imena[k]).source);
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

// КЛАДОВКА МЕНЬШЕ ПОРОГА БЕЗ СТОРОНЫ НА ЛИСТЕ — НАРУЖУ: настоящая геометрия листов e083 и e098 (общий файл примеров — его же читает trial_room.py)
type List = { what: string; c: [number, number]; widthCm: number; offset_cm: number; rooms: { id: string; name: string; areaM2: number; contour: [number, number][] }[] };
const LISTY = (JSON.parse(readFileSync(path.join(root, "tests/fixtures/dveri-vnutr.json"), "utf8")) as { listy: List[] }).listy;
const block = html.slice(html.indexOf("// TROPEN START"), html.indexOf("// TROPEN END"));
type Opening = { into?: boolean; hinge?: string; swing_cm?: number };
const tour = (max: number) => new Function("tredLim", "window", `${block}\nreturn { trOpeningsOf, trDveriKomnat };`)(
  () => ({ vnutr_chulan_max_m2: max }), {}) as {
  trOpeningsOf: (panel: unknown, rs: unknown[], noSwing: string) => { kind: string; pts: [number, number][] }[];
  trDveriKomnat: (data: unknown, noSwing: string) => { rooms_geo: Record<string, { openings: Opening[] }> };
};

describe.each(LISTY)("$what", (l) => {
  const panel = { id: "p", rooms: l.rooms, openings: [{ kind: "door", c: l.c, widthCm: l.widthCm }] };
  const line = l.c[0];   // дверь на правой стене кладовки: всё, что правее, — снаружи
  const end = (max: number) => tour(max).trOpeningsOf(panel, l.rooms, "vnutr").find((o) => o.kind === "door")!.pts[3]![0];
  const box = l.rooms.find((r) => r.id === "other-2")!.contour[2]!, k0 = l.rooms.find((r) => r.id === "other-2")!.contour[0]!;
  const kl = { w: box[0] - k0[0], d: box[1] - k0[1], openings: [{ kind: "door", wall: "east", offset_cm: l.offset_cm, width_cm: l.widthCm, swing_cm: l.widthCm, hinge: "left", bez_storony: true }] };

  it("2D-план: полотно в прихожую; без порога — было бы в кладовку", () => {
    expect(end(PLAN_EDITOR.vnutr_chulan_max_m2)).toBeGreaterThan(line);
    expect(end(0)).toBeLessThan(line);
  });

  it("3D, схема и зоны берут то же: из кладовки дверь открывается наружу", () => {
    const out = tour(PLAN_EDITOR.vnutr_chulan_max_m2).trDveriKomnat({ rooms_geo: { "other-2": kl }, trial: { panels: [panel] } }, "vnutr");
    expect(out.rooms_geo["other-2"]!.openings[0]!.into).toBe(false);
  });

  it("редактор плана (TS) — та же сторона", () => {
    expect(vnutrSide(l.c, [1, 0], l.rooms)).toBe(1);
  });
});
