import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// РАССТАНОВКА НА ПЛАНЕ (T-20261216-plan-mebel, владелец TG 5699): правила сдвига, поворота и наезда — один блок RASSTAVKA в странице
// /demo; им же пользуется «Планировка» показа /try (`pokaz-vid.js` работает в той же странице). Блок берём прямо из страницы.
type It = { x: number; y: number; rot?: number; w: number; d: number; role?: string };
type R = { w: number; d: number };
type Api = {
  rsMove: (it: It, others: It[], R: R, nx: number, ny: number) => { x: number; y: number; nx: number; ny: number };
  rsRotateTo: (it: It, R: R, rot: number) => { rot: number; x: number; y: number } | null;
  rsRotate90: (it: It, R: R, dir: number) => { rot: number; x: number; y: number } | null;
  rsSnapAngle: (a: number) => number;
  rsHits: (me: It, others: It[]) => boolean;
  rsOverlapArea: (me: It, others: It[]) => number;
  rsBox: (it: It) => { x0: number; y0: number; x1: number; y1: number; w: number; d: number };
};
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (src: string, n: string) => {
  const a = src.indexOf(`// ${n} START`), b = src.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return src.slice(a, b);
};
const make = (src: string) =>
  new Function(`${cut(src, "RASSTAVKA")};return {rsMove,rsRotateTo,rsRotate90,rsSnapAngle,rsHits,rsOverlapArea,rsBox};`)() as Api;
const api = make(html);

const ROOM: R = { w: 400, d: 300 };
const sofa = (o: Partial<It> = {}): It => ({ x: 200, y: 150, rot: 0, w: 200, d: 90, role: "диван", ...o });
const table = (o: Partial<It> = {}): It => ({ x: 300, y: 150, rot: 0, w: 80, d: 80, role: "стол", ...o });
const rug = (o: Partial<It> = {}): It => ({ x: 200, y: 150, rot: 0, w: 200, d: 140, role: "ковёр", ...o });

describe("rsMove — куда встанет предмет", () => {
  it("свободное место: встаёт куда тянут, на сетке 5 см", () => {
    const r = api.rsMove(sofa(), [], ROOM, 183, 152);
    expect(r.x).toBe(185);
    expect(r.y).toBe(150);
  });
  it("не выходит из комнаты и прилипает к стене в 12 см", () => {
    const r = api.rsMove(sofa(), [], ROOM, -500, 150);
    expect(r.x).toBe(100);                       // половина ширины — вплотную к левой стене
    const q = api.rsMove(sofa(), [], ROOM, 290, 150);
    expect(q.x).toBe(300);                       // до стены 10 < 12 — прилип
  });
  it("в соседа не вдавливается: остаётся как был; вдоль препятствия скользит", () => {
    const s = sofa({ x: 150, y: 150 }), t = table({ x: 300, y: 150 });
    const stop = api.rsMove(s, [t], ROOM, 250, 150);          // на стол — нельзя
    expect(stop.x).toBe(150);
    expect(api.rsHits({ ...s, x: stop.x, y: stop.y }, [t])).toBe(false);
    const slide = api.rsMove(s, [t], ROOM, 250, 100);         // сразу нельзя, по Y — можно
    expect(slide.x).toBe(150);
    expect(slide.y).toBe(100);
  });
  it("ковёр — подложка: на нём можно стоять, а сам он наезжает на что угодно", () => {
    const r = api.rsMove(sofa({ x: 100 }), [rug()], ROOM, 200, 150);
    expect(r.x).toBe(200);
    const k = api.rsMove(rug({ x: 100 }), [sofa(), table()], ROOM, 250, 150);
    expect(k.x).toBe(250);
    expect(api.rsHits(rug(), [sofa()])).toBe(false);
  });
  it("из наезда можно выбраться, вдавить глубже — нельзя", () => {
    const t = table({ x: 200, y: 150 }), s = sofa({ x: 200, y: 150 });   // уже наехали
    const out = api.rsMove(s, [t], ROOM, 200, 240);
    expect(out.y).toBe(240);
    const deeper = api.rsMove(sofa({ x: 200, y: 200 }), [t], ROOM, 200, 150);
    expect(deeper.y).toBe(200);
  });
});

describe("повороты", () => {
  it("90°: диван вдоль стены разворачивается и остаётся в комнате", () => {
    const s = sofa({ x: 100, y: 150, rot: 90, w: 200, d: 90 });          // стоит вертикально у левой стены (ширина по Y)
    const r = api.rsRotate90(s, ROOM, 1)!;
    expect(r.rot).toBe(180);
    const b = api.rsBox({ ...s, ...r });
    expect(b.x0).toBeGreaterThanOrEqual(0);
    expect(b.x1).toBeLessThanOrEqual(ROOM.w);
    expect(b.y0).toBeGreaterThanOrEqual(0);
    expect(b.y1).toBeLessThanOrEqual(ROOM.d);
  });
  it("у стены поворот заводит предмет внутрь, а не запрещается", () => {
    const s = sofa({ x: 45, y: 150, rot: 90 });                           // вертикально, вплотную к левой стене (глубина 90 → центр 45)
    const r = api.rsRotateTo(s, ROOM, 0)!;
    expect(r.x).toBe(100);                                                // горизонтальный диван: центр не ближе половины ширины
    expect(r.rot).toBe(0);
  });
  it("не влезает в комнату при повороте — null, предмет остаётся как был", () => {
    expect(api.rsRotateTo(sofa({ rot: 0 }), { w: 400, d: 150 }, 90)).toBeNull();
  });
  it("наезд на мебель при повороте не запрещает его", () => {
    const r = api.rsRotateTo(sofa({ x: 200, y: 150 }), ROOM, 90);
    expect(r).not.toBeNull();
  });
  it("свободный угол: шаг 5°, притяжение к 0/90/180/270", () => {
    expect(api.rsSnapAngle(37)).toBe(35);
    expect(api.rsSnapAngle(87)).toBe(90);
    expect(api.rsSnapAngle(-3)).toBe(0);
    expect(api.rsSnapAngle(268)).toBe(270);
    expect(api.rsSnapAngle(-95)).toBe(270);                               // -95° = 265°: в зоне притяжения 270
  });
});

describe("ковёр и габарит", () => {
  it("габарит повёрнутого предмета меняет ширину и глубину местами", () => {
    const b = api.rsBox(sofa({ rot: 90 }));
    expect(Math.round(b.w)).toBe(90);
    expect(Math.round(b.d)).toBe(200);
  });
  it("площадь наезда считается по габаритам и не считает ковёр", () => {
    expect(api.rsOverlapArea(sofa({ x: 200 }), [table({ x: 200 })])).toBeGreaterThan(0);
    expect(api.rsOverlapArea(sofa({ x: 200 }), [rug()])).toBe(0);
  });
});

describe("тест ловит поломку — мутации блока", () => {
  const mut = (from: string, to: string) => {
    const bad = html.replace(from, to);
    expect(bad).not.toBe(html);
    return make(bad);
  };
  it("прилипание к стене убрано — тест про 12 см падает", () => {
    const m = mut("RS_WALL=12,", "RS_WALL=0,");
    expect(m.rsMove(sofa(), [], ROOM, 290, 150).x).not.toBe(300);
  });
  it("проверка наезда убрана — предмет вдавливается в соседа", () => {
    const m = mut("return {x,y,nx,ny};}", "return {x:nx,y:ny,nx,ny};}");
    expect(m.rsMove(sofa({ x: 150, y: 150 }), [table()], ROOM, 250, 150).x).not.toBe(150);
  });
  it("ковёр перестал быть подложкой — он наезжает как твёрдый", () => {
    const m = mut("const rsRug=it=>!!(it&&it.role&&String(it.role).startsWith('ковёр'));", "const rsRug=it=>false;");
    expect(m.rsHits(rug(), [sofa()])).toBe(true);
  });
  it("поворот перестал держать комнату — предмет вылезает за стену", () => {
    const m = mut("if(b.x0<-0.5||b.y0<-0.5||b.x1>R.w+0.5||b.y1>R.d+0.5)return null;", "");
    expect(m.rsRotateTo(sofa({ rot: 0 }), { w: 400, d: 150 }, 90)).not.toBeNull();
  });
});
