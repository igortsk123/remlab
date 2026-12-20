import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// СТЕНЫ НАСТОЯЩЕЙ ТОЛЩИНЫ И БАЛКОН БЕЗ МЕБЕЛИ НА 2D-ПЛАНЕ ТУРА (T-20261213-etazhi-12, замечания владельца по 12 листам этажей): раньше 2D
// обводил контуры комнат одной толщиной — несущая и балконная стены выходили тонкими, а проём без подписи в ответе пропадал. Теперь стены — из
// полос `panel.walls` ответа. `fixtures/trial-plan-steny.json` — панели листов (e002, e007, e008, e012); функции берём прямо из страницы.
type Pt = [number, number];
type Wall = { win: boolean; rings: Pt[][] };
type Panel = { id: string; rooms: { id: string; flags?: string[] }[]; openings: unknown[]; walls?: unknown[]; furniture?: unknown[] };
type Plan = { walls?: Wall[]; furn?: { c: Pt; type: string }[]; ops: { kind: string; na_ulice?: boolean; pts: Pt[] }[]; tf: { id: string; ox: number; top: number; x0: number; y0: number }[] };
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (n: string) => {
  const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return html.slice(a, b);
};
const api = new Function(
  `const TR_EN=()=>false, trOutdoor=()=>false, window={__TOUR_EDITOR:{bez_otkryvaniya:'po_pravilu'}};\n${["TRLEAF", "TROPEN", "TRLAYOUT"].map(cut).join("\n")}\nreturn {trPlanLayout};`,
)() as { trPlanLayout: (PN: Panel[]) => Plan };
const DATA = JSON.parse(readFileSync("tests/unit/fixtures/trial-plan-steny.json", "utf8")) as Record<string, Panel[]>;

const inRing = ([x, y]: Pt, R: Pt[]) => R.reduce((c, a, i) => {
  const b = R[(i + R.length - 1) % R.length]!;
  return (a[1] > y) !== (b[1] > y) && x < ((b[0] - a[0]) * (y - a[1])) / (b[1] - a[1]) + a[0] ? !c : c;
}, false);
// стена в точке (см листа): число накрывших колец нечётно хотя бы у одной полосы (дыры — `evenodd`)
const wallAt = (P: Plan, id: string, x: number, y: number) => {
  const t = P.tf.find((q) => q.id === id)!;
  const p: Pt = [t.ox + (x - t.x0) / 100, t.top + (y - t.y0) / 100];
  return P.walls!.some((w) => w.rings.filter((r) => inRing(p, r)).length % 2 === 1);
};
// сколько метров стены на отрезке поперёк неё: шаг 1 см
const span = (P: Plan, id: string, axis: "x" | "y", x: number, y: number, from: number, to: number) => {
  let n = 0;
  for (let k = from; k < to; k++) if (wallAt(P, id, axis === "x" ? k + 0.5 : x, axis === "y" ? k + 0.5 : y)) n++;
  return n / 100;
};
const run = (name: string) => {
  const panels = DATA[name]!;
  return { P: api.trPlanLayout(panels), id: panels[0]!.id };
};

describe("2D тура: стены из ответа настоящей толщины", () => {
  it("e002: стена между гостиной и балконом не тоньше 0,4 м", () => {
    const { P, id } = run("e002");
    expect(span(P, id, "x", 0, 250, 605, 725)).toBeGreaterThanOrEqual(0.4);
  });
  it("e012: несущая стена гостиная — спальня не тоньше 0,4 м", () => {
    const { P, id } = run("e012");
    expect(span(P, id, "y", 500, 0, 660, 780)).toBeGreaterThanOrEqual(0.4);
  });
  it("e008: в стене кухня — прихожая есть разрыв (проём без записи в openings)", () => {
    const { P, id } = run("e008");
    let gap = 0, best = 0;
    for (let y = 20; y < 278; y++) { gap = wallAt(P, id, 283.5, y + 0.5) ? 0 : gap + 1; best = Math.max(best, gap); }
    expect(best / 100).toBeGreaterThanOrEqual(0.75);
  });
  it("старый тур без полос стен — поля walls нет, рисуется по контурам, как раньше", () => {
    const panels = DATA.e002!.map((p) => ({ ...p, walls: undefined })) as Panel[];
    expect(api.trPlanLayout(panels).walls).toBeUndefined();
  });
});

describe("2D тура: балкон без мебели и окон", () => {
  it("e002: все пять «окон» ответа рисуются окнами — окно у балкона не превращается в стену (владелец TG 8026, ❓147)", () => {
    const { P } = run("e002");   // прежнее правило К2 снимало три «окна» ограждения балкона; теперь ответ нейросети как есть
    expect(P.ops.filter((o) => o.na_ulice)).toHaveLength(0);
    expect(P.ops.filter((o) => o.kind === "window")).toHaveLength(5);
  });
  it("e002: у окна балкона подоконная полоса есть — окно не сносится в стену", () => {
    const { P, id } = run("e002");
    const t = P.tf.find((q) => q.id === id)!;
    const x = t.ox + (812 - t.x0) / 100;
    expect(P.walls!.filter((w) => w.win && w.rings[0]!.every((q) => Math.abs(q[0] - x) < 0.2)).length).toBeGreaterThan(0);
  });
  it("e007: окно у остекления балкона остаётся окном — у полосы балкона есть подоконная часть", () => {
    const { P, id } = run("e007");
    const t = P.tf.find((q) => q.id === id)!;
    const uBalkona = P.walls!.filter((w) => w.rings[0]!.some((q) => Math.abs(q[0] - (t.ox + (0 - t.x0) / 100)) < 0.05));
    expect(uBalkona.length).toBeGreaterThan(0);
    expect(uBalkona.filter((w) => w.win).length).toBeGreaterThan(0);
  });
  it("окна балкона и лоджии рисуются по ответу нейросети: окон на плане ровно столько, сколько в ответе; нет окон в ответе — нет и на плане", () => {
    // ответ нейросети как есть (ADR-0569): правило «окно между балконом/лоджией и улицей не рисуем» (13.12) снято; свои окна балкон не придумывает
    expect(html, "в странице нет пропуска окон у улицы (na_ulice)").not.toContain("na_ulice");
    for (const name of Object.keys(DATA)) {
      const panels = DATA[name]!;
      const inAnswer = panels.reduce((n, p) => n + (p.openings as { kind: string }[]).filter((o) => o.kind === "window").length, 0);
      expect(api.trPlanLayout(panels).ops.filter((o) => o.kind === "window"), name).toHaveLength(inAnswer);
      expect(api.trPlanLayout(panels).ops.filter((o) => o.na_ulice), `${name}: окно помечено «на улицу»`).toHaveLength(0);
      const bez = panels.map((p) => ({ ...p, openings: (p.openings as { kind: string }[]).filter((o) => o.kind !== "window") }));
      expect(api.trPlanLayout(bez).ops.filter((o) => o.kind === "window"), `${name} без окон`).toHaveLength(0);
    }
  });
  it("e002: мебель на балконе не показывается, остальная — вся", () => {
    const panels = DATA.e002!;
    const table = { type: "table", c: [740, 160], w: 60, d: 60, rot: 0, ru: "стол", en: "table" };   // середина балкона
    const before = api.trPlanLayout(panels).furn?.length ?? 0;
    const P = api.trPlanLayout([{ ...panels[0]!, furniture: [...(panels[0]!.furniture ?? []), table] }]);
    expect(before).toBeGreaterThan(0);
    expect(P.furn).toHaveLength(before);
  });
});

describe("2D тура: «~» у примерной площади — везде одним правилом", () => {
  const line = (n: string) => html.split("\n").find((s) => s.startsWith(`function ${n}(`))!;
  const txt = new Function(
    `const LANG="ru", D={apartment_rooms:[{id:"c",flags:["area_approx"]}]}, areaPanelRooms=()=>[{id:"a",flags:["area_approx"]},{id:"b",flags:["area_from_label"]}];\n${["homeM2", "areaIsApprox", "areaApprox", "areaTxt"].map(line).join("\n")}\nreturn areaTxt;`,
  )() as (id: string, a: number | null) => string;
  it("метка нейросети даёт «~», площадь с листа — без него, без площади — пусто", () => {
    expect([txt("a", 7.85), txt("b", 16.9), txt("c", 3), txt("a", null)]).toEqual(["~7,85 м²", "16,9 м²", "~3 м²", ""]);
  });
});
