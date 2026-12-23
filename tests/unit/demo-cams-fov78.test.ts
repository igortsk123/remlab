import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z87 (22.12, директор по слову владельца 08.11/17.10): подбор ракурсов — объектив ≤ 78° (кроме тесной комнаты: ванная < 6 м², кладовая < 2 м²,
// у них своя запасная ступень), и вид 2 не ближе `CAM_V2.c2MainNear` к главной вещи: у спальни 2 вид 2 стоял в 60 см от кровати при объективе 90 —
// кровать на переднем плане выходила огромной и растянутой (живой тур qQaLZ2Mg…, 22.12).
type It = { role: string; x: number; y: number; rot: number; w: number; d: number; h: number | null };
type Cam = { name: string; x: number; y: number; rot: number; fov: number };
type Fx = { room: { w: number; d: number; kind?: string; openings: unknown[] }; variants: { id: string; style: string; items: It[] }[] };
type Api = {
  camPairAll: (L: It[][], W: number, H: number, cs: { x: number; y: number }[]) => { cams: Cam[]; warns: string[] };
  camMainNear: (c: Cam, its: It[], W: number, H: number) => number;
  CAM_V2: { c2MainNear: number };
  CAM_FOVS: number[];
  CAMS_VER: string;
};
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const block = html.slice(html.indexOf("// CAMFIT START"), html.indexOf("// CAMFIT END"));
const apiOf = (fx: Fx) => new Function("D", `${block};return {camPairAll,camMainNear,CAM_V2,CAM_FOVS};`)({ room: fx.room }) as Api;
const its = (v: { items: It[] }) => v.items.map((it) => ({ ...it, x: +it.x, y: +it.y, w: +it.w, d: +it.d, rot: +it.rot || 0 }));
const corners = (W: number, H: number) => [{ x: 3, y: 3 }, { x: W - 3, y: 3 }, { x: W - 3, y: H - 3 }, { x: 3, y: H - 3 }];
const load = (f: string) => JSON.parse(readFileSync(f, "utf8")) as Fx;

describe("Z87: объектив подбора ≤ 78°, вид 2 не вплотную к главной вещи", () => {
  it("список объективов обычной комнаты — 72 и 78; версия кэша ракурсов поднята", () => {
    const api = apiOf(load("tests/fixtures/demo-bedroom-2-one-1107.json"));
    expect(api.CAM_FOVS).toEqual([72, 78]);
    expect(api.CAM_V2.c2MainNear).toBeGreaterThanOrEqual(100);
    expect(html).toContain("const CAMS_VER='v18-view100'");
  });
  it("спальня 2 (слепок 07.11, три стиля): оба вида ≤ 78°, вид 2 не ближе c2MainNear к кровати (до: объектив 90, кровать в 60 см)", () => {
    const fx = load("tests/fixtures/demo-bedroom-2-one-1107.json"), api = apiOf(fx), { w: W, d: H } = fx.room;
    for (const v of fx.variants) {
      const list = its(v), pr = api.camPairAll([list], W, H, corners(W, H));
      expect(pr.cams.length, v.style).toBe(2);
      for (const c of pr.cams) expect(c.fov, `${v.style} ${c.name}`).toBeLessThanOrEqual(78);
      const near = api.camMainNear(pr.cams[1]!, list, W, H);
      expect(near, `${v.style}: вид 2 — до главной вещи, см`).toBeGreaterThanOrEqual(api.CAM_V2.c2MainNear - 1e-9);
    }
  }, 120_000);
  it("гостиная (слепок 07.11): объектив обоих видов ≤ 78°", () => {
    const fx = load("tests/fixtures/demo-layouts-neo-0711.json"), api = apiOf(fx), { w: W, d: H } = fx.room;
    const v = fx.variants[0]!, pr = api.camPairAll([its(v)], W, H, corners(W, H));
    for (const c of pr.cams) expect(c.fov, c.name).toBeLessThanOrEqual(78);
  }, 120_000);
});
