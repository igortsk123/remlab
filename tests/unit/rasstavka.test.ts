import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// РАССТАНОВКА НА ПЛАНЕ (T-20261216-plan-mebel, владелец TG 5699): правила сдвига, поворота и наезда — один блок RASSTAVKA в странице
// /demo; им же пользуется «Планировка» показа /try (`pokaz-vid.js` работает в той же странице). Блок берём прямо из страницы.
type It = { x: number; y: number; rot?: number; w: number; d: number; role?: string };
type R = { w: number; d: number };
type Wall = number[][][];
type Api = {
  rsMove: (it: It, others: It[], R: R, nx: number, ny: number) => { x: number; y: number; nx: number; ny: number };
  rsRotateTo: (it: It, R: R, rot: number) => { rot: number; x: number; y: number } | null;
  rsRotate90: (it: It, R: R, dir: number) => { rot: number; x: number; y: number } | null;
  rsSnapAngle: (a: number) => number;
  rsHits: (me: It, others: It[]) => boolean;
  rsOverlapArea: (me: It, others: It[]) => number;
  rsBox: (it: It) => { x0: number; y0: number; x1: number; y1: number; w: number; d: number };
  rsFrame: (R: R, t: number) => Wall[];
  rsWallHit: (it: It, walls: Wall[]) => boolean;
  rsStick: (it: It, walls: Wall[], maxd?: number, ok?: (x: number, y: number) => boolean) => { x: number; y: number };
  rsTidy: (it: It, others: It[], walls: Wall[], R: R, opt?: { gap?: number; line?: number; stick?: number }) => { x: number; y: number; ok: boolean; guides: { os: string; v: number; a: number; b: number }[] };
  rsAlign: (it: It, others: It[], walls: Wall[], R: R, thr?: number, gap?: number) => { x: number; y: number; guides: unknown[] };
  rsNearestFree: (it: It, others: It[], walls: Wall[], R: R, gap: number) => { x: number; y: number } | null;
  rsGapBetween: (a: unknown, b: unknown) => number;
};
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (src: string, n: string) => {
  const a = src.indexOf(`// ${n} START`), b = src.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return src.slice(a, b);
};
const make = (src: string) =>
  new Function(`${cut(src, "RASSTAVKA")};return {rsMove,rsRotateTo,rsRotate90,rsSnapAngle,rsHits,rsOverlapArea,rsBox,rsFrame,rsWallHit,rsStick,rsTidy,rsAlign,rsNearestFree,rsGapBetween};`)() as Api;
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
  it("зазор между предметами обнулили в настройке — предметы снова встают впритык", () => {
    const m = mut("const RS_GAP=10,", "const RS_GAP=0,");
    const r = m.rsTidy(komod({ x: 30, y: 150 }), [krovat()], WALLS, SPALNYA);
    expect(Math.min(...gapsTo(m, r, krovat()))).toBeLessThan(10 - 0.1);
  });
  it("стену перестали проверять — предмет заходит в неё", () => {
    const m = mut("if(walls&&walls.length&&rsWallHit(t,walls))return false;", "");
    const r = m.rsTidy(krovat({ x: 98 }), [], WALLS, SPALNYA);
    expect(api.rsWallHit({ ...krovat(), x: r.x, y: r.y }, WALLS)).toBe(true);
  });
  it("прилипание отключили — предмет остаётся в стороне от стены", () => {
    const m = mut("if(best&&(!ok||ok(x+best.v[0]*best.t,y+best.v[1]*best.t))){", "if(false){");
    const r = m.rsTidy(krovat({ x: 112 }), [], WALLS, SPALNYA);
    expect(r.x - 100).toBeGreaterThan(1);
  });
  it("«в линию» без порога — выравнивает и далёкое", () => {
    const m = mut("Math.abs(dl)<thr&&Math.abs(dl)>0.01", "Math.abs(dl)>0.01");
    const r = m.rsAlign(stul({ y: 166 }), [stol()], [], SVOBODA, 10, 10);
    expect(r.y).not.toBe(166 as number);
  });
});

// ПОРЯДОК НА ПЛАНЕ (TG 5734/5736/5738): не в стену, липнет к стене, зазор 10 см, «в линию» только ближе порога
const SPALNYA: R = { w: 362, d: 478 };
const WALLS = api.rsFrame(SPALNYA, 20);                                  // стена 20 см снаружи комнаты, как в квартире владельца
const SVOBODA: R = { w: 400, d: 300 };
const krovat = (o: Partial<It> = {}): It => ({ x: 110, y: 218, rot: 90, w: 160, d: 200, role: "кровать", ...o });
const tumba = (o: Partial<It> = {}): It => ({ x: 30, y: 113, rot: 90, w: 45, d: 40, role: "тумба прикроватная", ...o });
const stol = (o: Partial<It> = {}): It => ({ x: 300, y: 150, rot: 0, w: 80, d: 60, role: "стол", ...o });
const komod = (o: Partial<It> = {}): It => ({ ...tumba(), role: "комод", ...o });          // не «прикроватная»: ей 10 см до кровати нужны
const stul = (o: Partial<It> = {}): It => ({ x: 100, y: 150, rot: 0, w: 60, d: 70, role: "стул", ...o });
const gapsTo = (a: Api, p: { x: number; y: number }, o: It) => [a.rsGapBetween(a.rsBox({ ...tumba(), x: p.x, y: p.y }), a.rsBox(o))];

describe("предмет и стена", () => {
  it("вплотную к стене — не наезд; на 1 см глубже — наезд (в том числе повёрнутый)", () => {
    expect(api.rsWallHit(krovat({ x: 100 }), WALLS)).toBe(false);          // кровать повёрнута: по X она 200 см — левый край ровно на стене
    expect(api.rsWallHit(krovat({ x: 99 }), WALLS)).toBe(true);
    expect(api.rsWallHit(sofa({ x: 100, y: 45, rot: 0 }), WALLS)).toBe(false);
    expect(api.rsWallHit(sofa({ x: 100, y: 44, rot: 0 }), WALLS)).toBe(true);
    expect(api.rsWallHit({ x: 30, y: 30, rot: 45, w: 100, d: 40 }, WALLS)).toBe(true);        // угол вылез за стену
    expect(api.rsWallHit({ x: 200, y: 150, rot: 45, w: 100, d: 40 }, WALLS)).toBe(false);
  });
  it("отпустили у стены — прилипает вплотную, зазор 0, наложения 0 (кровать у владельца: голова была в стене)", () => {
    const r = api.rsTidy(krovat({ x: 112 }), [], WALLS, SPALNYA);
    expect(r.ok).toBe(true);
    expect(Math.abs(r.x - 100)).toBeLessThan(0.1);                        // край кровати — на стене
    expect(api.rsWallHit({ ...krovat(), x: r.x, y: r.y }, WALLS)).toBe(false);
    const внутри = api.rsTidy(krovat({ x: 98 }), [], WALLS, SPALNYA);       // зашла в стену — вышла и прилипла
    expect(Math.abs(внутри.x - 100)).toBeLessThan(0.1);
    expect(api.rsWallHit({ ...krovat(), x: внутри.x, y: внутри.y }, WALLS)).toBe(false);
  });
  it("далеко от стены (дальше дальности прилипания) — остаётся где стоит", () => {
    const r = api.rsTidy(krovat({ x: 160 }), [], WALLS, SPALNYA);          // до стены 60 см
    expect(r.x).toBe(160);
  });
  it("повёрнутый предмет липнет своей стороной: диван под 90° — к левой стене короткой стороной", () => {
    const r = api.rsStick(sofa({ x: 60, y: 150, rot: 90 }), WALLS);       // по X он 90 см: край на 15 см от стены
    expect(Math.abs(r.x - 45)).toBeLessThan(0.1);
  });
  it("в углу липнет к двум стенам", () => {
    const r = api.rsStick(sofa({ x: 120, y: 55, rot: 0 }), WALLS);
    expect(Math.abs(r.x - 100)).toBeLessThan(0.1);
    expect(Math.abs(r.y - 45)).toBeLessThan(0.1);
  });
});

describe("снят фокус: зазор, наложения, линия", () => {
  it("тумбы наехали на кровать (кадр владельца): после снятия фокуса наложений и захода в стену нет, тумба у стены", () => {
    const bed = krovat();
    for (const t of [tumba(), tumba({ y: 150 }), tumba({ x: 40, y: 140 }), tumba({ y: 323 }), tumba({ y: 290, x: 40 })]) {
      const r = api.rsTidy(t, [bed], WALLS, SPALNYA);
      expect(r.ok).toBe(true);
      const b = api.rsBox({ ...t, x: r.x, y: r.y });
      expect(api.rsGapBetween(b, api.rsBox(bed))).toBeGreaterThanOrEqual(0);                      // прикроватная тумба — вплотную к кровати можно
      expect(api.rsHits({ ...t, x: r.x, y: r.y }, [bed])).toBe(false);
      expect(api.rsWallHit({ ...t, x: r.x, y: r.y }, WALLS)).toBe(false);
      expect(b.x0).toBeLessThan(0.1);                                       // прилипла к левой стене — в одну линию с кроватью
    }
  });
  it("зазор — настройка, не число в коде: другой зазор в параметре даёт другое расстояние", () => {
    const bed = krovat();
    const a = api.rsTidy(komod({ y: 150 }), [bed], WALLS, SPALNYA, { gap: 10 }), b = api.rsTidy(komod({ y: 150 }), [bed], WALLS, SPALNYA, { gap: 30 });
    const g = (p: { x: number; y: number }) => api.rsGapBetween(api.rsBox({ ...komod(), x: p.x, y: p.y }), api.rsBox(bed));
    expect(g(a)).toBeGreaterThanOrEqual(10 - 0.1); expect(g(a)).toBeLessThan(11);
    expect(g(b)).toBeGreaterThanOrEqual(30 - 0.1); expect(g(b)).toBeLessThan(31);
    expect(readFileSync("tools/scout/flat215-demo/index.html", "utf8").match(/const RS_GAP=10,/g)?.length).toBe(1);   // число — в одном месте
  });
  it("предмет, и так стоящий как надо, не двигается", () => {
    const r = api.rsTidy(tumba({ y: 100 }), [krovat()], WALLS, SPALNYA);   // зазор до кровати 15,5 см, у стены x0=10 → прилипнет на 10 см к стене, больше ничего
    expect(Math.abs(r.y - 100)).toBeLessThan(0.1);
    expect(r.ok).toBe(true);
  });
  it("негде встать (комната мала) — остаётся как был, ok=false", () => {
    const r = api.rsTidy(sofa({ x: 90, y: 60 }), [sofa({ x: 95, y: 70, w: 400, d: 400 })], api.rsFrame({ w: 180, d: 120 }, 20), { w: 180, d: 120 });
    expect(r.ok).toBe(false);
    expect(r.x).toBe(90);
  });
  it("«в линию»: ближе 10 см к линии соседа — встаёт ровно на неё; дальше — не трогаем; ковёр линий не даёт", () => {
    const s = stol();                                                      // линии по Y: 120, 150, 180
    const близко = api.rsAlign(stul({ y: 154 }), [s], [], SVOBODA, 10, 10);
    expect(api.rsBox({ ...stul(), x: близко.x, y: близко.y }).y0).toBeCloseTo(120, 5);   // край на линию стола
    expect(близко.guides.length).toBe(1);
    const далеко = api.rsAlign(stul({ y: 166 }), [s], [], SVOBODA, 10, 10);
    expect(далеко.y).toBe(166);
    expect(далеко.guides.length).toBe(0);
    const ковёр = api.rsAlign(stul({ y: 154 }), [rug({ x: 300, y: 150, w: 80, d: 60 })], [], SVOBODA, 10, 10);
    expect(ковёр.y).toBe(154);
  });
  it("«в линию» не уводит предмет в стену или на соседа — тогда остаётся где был", () => {
    const стенка = api.rsAlign(stul({ x: 100, y: 154 }), [stol()], api.rsFrame({ w: 400, d: 200 }, 20), { w: 400, d: 200 }, 10, 10);
    expect(api.rsWallHit({ ...stul(), x: стенка.x, y: стенка.y }, api.rsFrame({ w: 400, d: 200 }, 20))).toBe(false);
  });
  it("три-четыре предмета подряд: каждый после снятия фокуса — без наложений, зазор ≥10 см", () => {
    const bed = krovat(), t1 = tumba({ y: 140 }), t2 = tumba({ y: 300 }), sh = { x: 200, y: 40, rot: 0, w: 120, d: 60, role: "шкаф" };
    const all: It[] = [bed, t1, t2, sh];
    for (const it of [t1, t2, bed]) {
      const r = api.rsTidy(it, all, WALLS, SPALNYA);
      expect(r.ok).toBe(true);
      it.x = r.x; it.y = r.y;
    }
    for (const a of all) {
      expect(api.rsWallHit(a, WALLS)).toBe(false);
      for (const b of all) if (a !== b) expect(api.rsGapBetween(api.rsBox(a), api.rsBox(b))).toBeGreaterThanOrEqual('кровать тумба прикроватная'.includes(a.role!) && 'кровать тумба прикроватная'.includes(b.role!) && a.role !== b.role ? 0 : 10 - 0.1);
    }
  });
});

describe("кровать и прикроватная тумба — вплотную можно (владелец, ❓5)", () => {
  const bed = krovat();
  it("прикроватная тумба в 3 см от кровати не двигается, а комод на том же месте отодвигается до 10 см", () => {
    const pair = api.rsTidy(tumba({ y: 112.5 }), [bed], WALLS, SPALNYA);        // как у владельца: тумба рядом с кроватью, зазор около 3 см
    expect(pair.ok).toBe(true);
    expect(api.rsGapBetween(api.rsBox({ ...tumba(), x: pair.x, y: pair.y }), api.rsBox(bed))).toBeLessThan(10 - 0.1);
    const kom = api.rsTidy(komod({ y: 112.5 }), [bed], WALLS, SPALNYA);
    expect(api.rsGapBetween(api.rsBox({ ...komod(), x: kom.x, y: kom.y }), api.rsBox(bed))).toBeGreaterThanOrEqual(10 - 0.1);
  });
  it("но наезжать на кровать прикроватная тумба по-прежнему не может", () => {
    const r = api.rsTidy(tumba({ x: 60, y: 150 }), [bed], WALLS, SPALNYA);
    expect(r.ok).toBe(true);
    expect(api.rsHits({ ...tumba(), x: r.x, y: r.y }, [bed])).toBe(false);
    expect(api.rsGapBetween(api.rsBox({ ...tumba(), x: r.x, y: r.y }), api.rsBox(bed))).toBeGreaterThanOrEqual(0);
  });
  it("мутация: исключение убрано — тумба снова отодвигается на 10 см", () => {
    const bad = html.replace("if(rsPara(it,o)){", "if(false){");
    expect(bad).not.toBe(html);
    const m = make(bad), r = m.rsTidy(tumba({ y: 112.5 }), [bed], WALLS, SPALNYA);
    expect(api.rsGapBetween(api.rsBox({ ...tumba(), x: r.x, y: r.y }), api.rsBox(bed))).toBeGreaterThanOrEqual(10 - 0.1);
  });
});
