import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z87 п.2 (23.12, директор): мера камеры (`camV2Raw`) и покрытие точки (`camCover` → `camMask`) считаются ОДИН РАЗ на камеру в пределах одного подбора пары
// (`camPairV2` → кэш `CAM_RAWC`). Подбор зовёт их для одной и той же камеры по многу раз (три захода `camPairV2k`, ступени отбора, итог `camV2Out`; на гостиной 07.11 —
// 125 488 вызовов меры при 44 490 разных). Кэш не должен менять ответ ни на бит и должен реально снижать число расчётов.
type It = { role: string; x: number; y: number; rot: number; w: number; d: number; h: number | null; leaf?: boolean };
type Cam = { name: string; x: number; y: number; rot: number; fov: number };
type Ir = { wall: string; ir: { kind: string; groups: Record<string, { rotYDeg: number }> } };
type Room = { w: number; d: number; openings: unknown[]; openings_ir: Ir[] };
type Fx = { room: Room; variants: { style: string; items: It[] }[] };
type Pair = { cams: Cam[]; warns: string[]; relax: number; how: string };
type Api = { camPairAll: (L: It[][], W: number, H: number, cs: { x: number; y: number }[]) => Pair };
type Cnt = { __nS?: number; __nM?: number };

const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const block = html.slice(html.indexOf("// CAMFIT START"), html.indexOf("// CAMFIT END"));
const fx = JSON.parse(readFileSync("tests/fixtures/demo-bedroom-2-one-1107.json", "utf8")) as Fx;
const W = fx.room.w, H = fx.room.d;
const corners = [{ x: 3, y: 3 }, { x: W - 3, y: 3 }, { x: W - 3, y: H - 3 }, { x: 3, y: H - 3 }];
const its = (v: { items: It[] }) => v.items.map((it) => ({ ...it, x: +it.x, y: +it.y, w: +it.w, d: +it.d, rot: +it.rot || 0 }));
const roomWith = (deg: number) => { const r = structuredClone(fx.room); r.openings_ir.find((x) => x.ir.kind === "door")!.ir.groups.leaf!.rotYDeg = deg; return r; };

// счётчики вызовов `camV2State` (мера «предмет × окно») и `camMask` (маска покрытия) — подставляются в текст кода; `cache=false` — подбор без кэша, как до п.2
const SCOPE = "const own=!CAM_RAWC;";
const run = (room: Room, cache: boolean) => {
  const D: Cnt & { room: Room } = { room };
  let src = block.replace("function camV2State(w,it){", "function camV2State(w,it){D.__nS=(D.__nS||0)+1;")
    .replace("function camMask(c,its,W,H,o){", "function camMask(c,its,W,H,o){D.__nM=(D.__nM||0)+1;");
  if (!cache) src = src.replace(SCOPE, "const own=false;");
  const api = new Function("D", `${src};return {camPairAll};`)(D) as Api;
  const pr = api.camPairAll([its(fx.variants[0]!)], W, H, corners);
  return { pr, n: { state: D.__nS ?? 0, mask: D.__nM ?? 0 } };
};

describe("Z87 п.2: мера и покрытие камеры — один раз на камеру, ответ тот же", () => {
  it("защита теста: в коде есть область кэша и оба счётчика встали", () => {
    expect(block).toContain(SCOPE);
    expect(block).toContain("function camV2State(w,it){");
    expect(block).toContain("function camMask(c,its,W,H,o){");
    expect(block).toContain("function camCoverM(");
    expect(block).toContain("function camLeafMerge(");
  });
  for (const [name, deg] of [["дверь закрыта (как в демо)", 0], ["створка открыта в комнату (−99°, мебели добавляется предмет)", -99]] as const) {
    it(`${name}: ответ с кэшем и без — тот же (камеры, WARN, ступень), расчётов меры и масок заметно меньше`, () => {
      const room = roomWith(deg), a = run(room, true), b = run(room, false);
      expect(a.pr.cams.length).toBe(2);
      expect(a.pr).toEqual(b.pr);
      expect(b.n.state, "без кэша счётчик меры сработал").toBeGreaterThan(1000);
      expect(b.n.mask, "без кэша счётчик масок сработал").toBeGreaterThan(100);
      expect(a.n.state, `мера: с кэшем ${a.n.state}, без ${b.n.state}`).toBeLessThan(b.n.state * 0.85);
      expect(a.n.mask, `маски: с кэшем ${a.n.mask}, без ${b.n.mask}`).toBeLessThanOrEqual(b.n.mask);
    }, 600_000);
  }
});
