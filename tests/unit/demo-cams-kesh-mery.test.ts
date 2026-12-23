import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z87 п.2 (23.12, директор): мера камеры (`camV2Raw`) и покрытие точки (`camCover` → `camMask`) считаются ОДИН РАЗ на камеру. Подбор зовёт их для одной и той же камеры
// по многу раз (заходы `camPairV2k`, ступени отбора, итог `camV2Out`, потом подбор по каждому стилю; на гостиной 07.11 — 125 488 вызовов меры при 44 490 разных).
// Кэш — `CAM_RAWC`: свой на один `camPairV2` или общий на сборку комнаты (`opt.rawc` от `demo-cams.mjs`, как `opt.cvc`). Он не должен менять ответ ни на бит
// и должен реально снижать число расчётов.
type It = { role: string; x: number; y: number; rot: number; w: number; d: number; h: number | null; leaf?: boolean };
type Cam = { name: string; x: number; y: number; rot: number; fov: number };
type Ir = { wall: string; ir: { kind: string; groups: Record<string, { rotYDeg: number }> } };
type Room = { w: number; d: number; openings: unknown[]; openings_ir: Ir[] };
type Fx = { room: Room; variants: { style: string; items: It[] }[] };
type Pair = { cams: Cam[]; warns: string[]; relax: number; how: string };
type Api = { camPairAll: (L: It[][], W: number, H: number, cs: { x: number; y: number }[], opt?: { rawc?: object; cvc?: Map<unknown, unknown>; rawcap?: number; rawstat?: { max: number; ev: number } }) => Pair };
type Cnt = { __nS?: number; __nM?: number };

const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const block = html.slice(html.indexOf("// CAMFIT START"), html.indexOf("// CAMFIT END"));
const fx = JSON.parse(readFileSync("tests/fixtures/demo-bedroom-2-one-1107.json", "utf8")) as Fx;
const W = fx.room.w, H = fx.room.d;
const corners = [{ x: 3, y: 3 }, { x: W - 3, y: 3 }, { x: W - 3, y: H - 3 }, { x: 3, y: H - 3 }];
const its = (v: { items: It[] }) => v.items.map((it) => ({ ...it, x: +it.x, y: +it.y, w: +it.w, d: +it.d, rot: +it.rot || 0 }));
const roomWith = (deg: number) => { const r = structuredClone(fx.room); r.openings_ir.find((x) => x.ir.kind === "door")!.ir.groups.leaf!.rotYDeg = deg; return r; };

// счётчики вызовов `camV2State` (мера «предмет × окно») и `camMask` (маска покрытия) подставляются в текст кода; `cache=false` — подбор без кэша, как до п.2
const SCOPE = "const own=!CAM_RAWC, ext=opt&&opt.rawc;";
const make = (room: Room, cache: boolean) => {
  const D: Cnt & { room: Room } = { room };
  let src = block.replace("function camV2State(w,it){", "function camV2State(w,it){D.__nS=(D.__nS||0)+1;")
    .replace("function camMask(c,its,W,H,o){", "function camMask(c,its,W,H,o){D.__nM=(D.__nM||0)+1;");
  if (!cache) src = src.replace(SCOPE, "const own=false, ext=null;");
  const api = new Function("D", `${src};return {camPairAll};`)(D) as Api;
  const L = [its(fx.variants[0]!)];
  const go = (opt?: { rawc?: object; cvc?: Map<unknown, unknown>; rawcap?: number; rawstat?: { max: number; ev: number } }) => {
    const s0 = D.__nS ?? 0, m0 = D.__nM ?? 0, pr = api.camPairAll(L, W, H, corners, opt);
    return { pr, state: (D.__nS ?? 0) - s0, mask: (D.__nM ?? 0) - m0 };
  };
  return { go };
};

describe("Z87 п.2: мера и покрытие камеры — один раз на камеру, ответ тот же", () => {
  it("защита теста: в коде есть область кэша и оба счётчика встали", () => {
    expect(block).toContain(SCOPE);
    expect(block).toContain("function camV2State(w,it){");
    expect(block).toContain("function camMask(c,its,W,H,o){");
    expect(block).toContain("function camCoverM(");
    expect(block).toContain("function camLeafMerge(");
  });
  it("ключ меры — вся камера и вид: тот же глаз, но вид 1 / вид 2 и другой смысл — своя мера (окно телефона судит главную группу вида), не чужая из кэша", () => {
    type R = { camV2Raw: (c: Record<string, unknown>, its: It[], W: number, H: number, ids: number[]) => unknown; camV2Set: (its: It[], I: unknown) => { ids: number[] }; camZ: () => { intent?: unknown } };
    // гостиная 07.11: у неё главное (диван) и то, что вид 2 обязан показать, — разные группы, у спальни они совпадают и вид на меру не влияет
    const lv = JSON.parse(readFileSync("tests/fixtures/demo-layouts-neo-0711.json", "utf8")) as Fx, LW = lv.room.w, LH = lv.room.d;
    const mk = (scoped: boolean) => new Function("D", `${block};${scoped ? "CAM_RAWC={raw:new WeakMap(),lm:new WeakMap(),cv:new WeakMap(),ms:[],n:0,cap:0,st:null};" : ""}return {camV2Raw,camV2Set,camZ};`)({ room: lv.room }) as R;
    const list = its(lv.variants[0]!), plain = mk(false), sc = mk(true), ids = plain.camV2Set(list, plain.camZ().intent).ids;
    const cams = (rot: number) => [{ x: LW / 2, y: LH / 2, rot, fov: 78, view: 0, kind: "far" }, { x: LW / 2, y: LH / 2, rot, fov: 78, view: 1, kind: "far" }, { x: LW / 2, y: LH / 2, rot, fov: 78, view: 1, kind: "dining" }, { x: LW / 2, y: LH / 2, rot, fov: 72, view: 0, kind: "far" }, { x: LW / 2, y: LH / 2, rot, fov: 78, view: 0, kind: "dining" }];
    let differ = 0, differView = 0, differKind = 0;
    for (let rot = 0; rot < 360; rot += 30) {
      const want = cams(rot).map((c) => JSON.stringify(plain.camV2Raw(c, list, LW, LH, ids)));
      if (new Set(want).size > 1) differ++;
      if (want[1] !== want[2]) differKind++;   // тот же вид 2, но «обеденный» смысл: окно телефона судит стол и стулья, а не диван
      if (want[2] !== want[4]) differView++;   // «обеденный» смысл у вида 1 и у вида 2: вид 1 всегда судит главную группу (диван)
      // с кэшем — в двух порядках: каждая камера получает свою меру, а не ту, что легла в кэш первой
      expect(cams(rot).map((c) => JSON.stringify(sc.camV2Raw(c, list, LW, LH, ids))), `rot ${rot}`).toEqual(want);
      const back = mk(true);   // чистый кэш, камеры в обратном порядке
      expect(cams(rot).reverse().map((c) => JSON.stringify(back.camV2Raw(c, list, LW, LH, ids))).reverse(), `rot ${rot}, обратный порядок`).toEqual(want);
    }
    expect(differ, "хотя бы при одном повороте мера видов/объективов разная — иначе тест ничего не проверяет").toBeGreaterThan(0);
    expect(differKind, "хотя бы при одном повороте смысл вида 2 («обеденный» или нет) в одной точке даёт разную меру").toBeGreaterThan(0);
    expect(differView, "хотя бы при одном повороте вид 1 и вид 2 с одним смыслом в одной точке дают разную меру").toBeGreaterThan(0);
  });
  it("мебель + створки: тот же массив, пока створки те же по содержимому; створку повернули — новый массив с новой створкой, не чужой из кэша", () => {
    type M = { camLeafMerge: (its: It[], LV: It[]) => It[] };
    const api = new Function("D", `${block};CAM_RAWC={raw:new WeakMap(),lm:new WeakMap(),cv:new WeakMap(),ms:[],n:0,cap:0,st:null};return {camLeafMerge};`)({ room: fx.room }) as M;
    const list = its(fx.variants[0]!), leaf = (x: number): It => ({ role: "створка двери", x, y: 40, rot: 99, w: 80, d: 4, h: 202.5, leaf: true });
    const a = api.camLeafMerge(list, [leaf(126)]), same = api.camLeafMerge(list, [leaf(126)]), moved = api.camLeafMerge(list, [leaf(300)]);
    expect(same, "те же створки — тот же массив (ключ кэша меры)").toBe(a);
    expect(moved).not.toBe(a);
    expect(moved[moved.length - 1]!.x, "створка в новом массиве — новая").toBe(300);
    expect(a[a.length - 1]!.x).toBe(126);
    expect(a.length).toBe(list.length + 1);
  });
  it("предел кэша своей области (страница, поток): вес держится у предела, давние записи вытесняются, ответ тот же, что без кэша; общий на сборку (opt.rawc) — без предела", () => {
    const room = roomWith(0), plain = make(room, false).go().pr, CAP = 4000;
    const st = { max: 0, ev: 0 }, small = make(room, true).go({ rawcap: CAP, rawstat: st });
    expect(small.pr, "с малым пределом ответ тот же").toEqual(plain);
    expect(st.ev, "малый предел вытеснял записи").toBeGreaterThan(100);
    expect(st.max, `вес сверх предела только на последнюю запись: ${st.max}`).toBeLessThanOrEqual(CAP + 60);
    const free = { max: 0, ev: 0 }, big = make(room, true).go({ rawcap: 1e9, rawstat: free });
    expect(big.pr).toEqual(plain);
    expect(free.ev, "без нужды вытеснения нет").toBe(0);
    expect(free.max, "вес кэша считается").toBeGreaterThan(CAP);
    expect(small.state, `малый предел пересчитывает больше: ${small.state} против ${big.state}`).toBeGreaterThan(big.state);
    const shared = { max: 0, ev: 0 }, o = { rawc: {} as Record<string, unknown>, cvc: new Map() }, sh = make(room, true).go({ ...o, rawstat: shared });
    expect(sh.pr).toEqual(plain);
    expect(shared.ev, "общий на сборку — без предела").toBe(0);
    expect((o.rawc as { cap: number }).cap, "у общего на сборку предел не ставится").toBe(0);
  }, 600_000);
  it("вытеснение — давнее по обращению: запись, к которой только что обратились, остаётся, уходит та, к которой не обращались (мера и покрытие)", () => {
    type S = { camV2Raw: (c: Record<string, unknown>, its: It[], W: number, H: number, ids: number[]) => unknown; camV2Set: (its: It[], I: unknown) => { ids: number[] }; camZ: () => { intent?: unknown }; camCoverM: (c: Record<string, unknown>, its: It[], W: number, H: number, part: boolean) => unknown };
    const scope = (cap: number) => ({ raw: new WeakMap(), lm: new WeakMap(), cv: new WeakMap(), ms: [] as unknown[], n: 0, cap, st: { max: 0, ev: 0 } });
    const mk = (R: ReturnType<typeof scope>) => new Function("D", "R", `${block};CAM_RAWC=R;return {camV2Raw,camV2Set,camZ,camCoverM};`)({ room: fx.room }, R) as S;
    const list = its(fx.variants[0]!), cam = (x: number) => ({ x, y: H / 2, rot: 90, fov: 78, view: 0, kind: "far" });
    const key = (c: ReturnType<typeof cam>) => [c.x, c.y, c.rot, c.fov, W, H, c.view, c.kind].join(",");
    // мера: запись = 3 + число строк (2 предмета → 5); предел 14 — две записи (10) влезают, третья (15) вытесняет ровно одну
    const R1 = scope(14), a1 = mk(R1), ids = a1.camV2Set(list, a1.camZ().intent).ids.slice(0, 2), A = cam(100), B = cam(140), C = cam(180);
    a1.camV2Raw(A, list, W, H, ids); a1.camV2Raw(B, list, W, H, ids); expect(R1.n).toBe(10);
    a1.camV2Raw(A, list, W, H, ids);                       // обратились к A — теперь давняя B
    a1.camV2Raw(C, list, W, H, ids);
    const m1 = (R1.raw as WeakMap<object, Map<string, unknown>>).get(list)!;
    expect(R1.st.ev, "вытеснена ровно одна запись").toBe(1);
    expect(m1.has(key(A)), "A — свежая по обращению, осталась").toBe(true);
    expect(m1.has(key(B)), "B — давняя, ушла").toBe(false);
    expect(m1.has(key(C))).toBe(true);
    expect(R1.n, "вес после вытеснения = вес живых записей").toBe(10);
    // запись вытеснена посреди собственного заполнения (предел меньше одной записи): остальные её строки в вес не идут — вес = вес живых (ноль)
    const R0 = scope(4), a0 = mk(R0), ids6 = a1.camV2Set(list, a1.camZ().intent).ids;
    expect(ids6.length, "строк больше, чем нужно, чтобы вытеснение пришло посреди заполнения").toBeGreaterThanOrEqual(4);
    a0.camV2Raw(A, list, W, H, ids6);
    expect((R0.raw as WeakMap<object, Map<string, unknown>>).get(list)!.size, "запись ушла").toBe(0);
    expect(R0.n, "вес вытесненной записи не копится дальше").toBe(0);
    // покрытие: вес = ⌈предметов/8⌉ + 1; предел на 2 записи с запасом, третья вытесняет одну
    const w = Math.ceil(list.length / 8) + 1, R2 = scope(Math.floor(w * 2.75)), a2 = mk(R2);
    a2.camCoverM(A, list, W, H, false); a2.camCoverM(B, list, W, H, false); expect(R2.n).toBe(w * 2);
    a2.camCoverM(A, list, W, H, false); a2.camCoverM(C, list, W, H, false);
    const m2 = (R2.cv as WeakMap<object, Map<string, unknown>>).get(list)!, k2 = (c: ReturnType<typeof cam>) => [c.x, c.y, c.rot, c.fov, W, H].join(",");
    expect(R2.st.ev).toBe(1);
    expect(m2.has(k2(A)), "покрытие A — свежее, осталось").toBe(true);
    expect(m2.has(k2(B)), "покрытие B — давнее, ушло").toBe(false);
    expect(R2.n, "вес покрытий после вытеснения").toBe(w * 2);
  });
  it("предел по умолчанию задан в коде (CAM_RAWC_CAP) и применяется к своей области", () => {
    expect(block).toMatch(/const CAM_RAWC_CAP=\d+;/);
    expect(block).toContain("o.cap=ext?(ext.cap||0):((opt&&opt.rawcap)||CAM_RAWC_CAP);");
    expect(Number(/const CAM_RAWC_CAP=(\d+);/.exec(block)![1])).toBeLessThanOrEqual(300000);
  });
  for (const [name, deg] of [["дверь закрыта (как в демо)", 0], ["створка открыта в комнату (−99°, в мебель добавляется створка)", -99]] as const) {
    it(`${name}: ответ с кэшем и без — тот же (камеры, WARN, ступень); с кэшем расчётов не больше`, () => {
      const room = roomWith(deg), a = make(room, true).go(), b = make(room, false).go();
      expect(a.pr.cams.length).toBe(2);
      expect(a.pr).toEqual(b.pr);
      expect(b.state, "без кэша счётчик меры сработал").toBeGreaterThan(1000);
      expect(b.mask, "без кэша счётчик масок сработал").toBeGreaterThan(100);
      expect(a.state, `мера: с кэшем ${a.state}, без ${b.state}`).toBeLessThanOrEqual(b.state);
      expect(a.mask, `маски: с кэшем ${a.mask}, без ${b.mask}`).toBeLessThanOrEqual(b.mask);
    }, 600_000);
    it(`${name}: общий на сборку кэш (opt.rawc) — второй подбор той же мебели берёт всё готовым (расчётов меры и масок < 10 % от первого), ответ тот же`, () => {
      const room = roomWith(deg), m = make(room, true), o = { rawc: {}, cvc: new Map() }, first = m.go(o), second = m.go(o), plain = make(room, false).go();
      expect(second.pr).toEqual(first.pr);
      expect(first.pr).toEqual(plain.pr);
      expect(first.state).toBeGreaterThan(1000);
      expect(second.state, `мера: второй подбор ${second.state}, первый ${first.state}`).toBeLessThan(first.state * 0.1);
      expect(second.mask, `маски: второй подбор ${second.mask}, первый ${first.mask}`).toBeLessThan(first.mask * 0.1);
    }, 600_000);
  }
});
