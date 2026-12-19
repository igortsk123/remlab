import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it, vi } from "vitest";

// Телефон, правка плана: щипок (два касания) ничего не выбирает — ни комнату, ни стену, в том числе щипок поперёк стены между двумя комнатами
// (T-20261218-shchipok-ne-vybor, p7). Код — прямо из `flat215-demo/index.html` (блок `TPG` перед `troDown`).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const i0 = html.indexOf("const TPG={"), i1 = html.indexOf("document.addEventListener('pointerdown',troTouchTrack", i0);
const block = i0 >= 0 && i1 > i0 ? html.slice(i0, i1) : "";

type Tro = Record<string, unknown>;
type Ev = { pointerType: string; pointerId: number; target?: unknown; __troSyn?: number };
class PE { type: string; pointerId = 0; pointerType = ""; __troSyn?: number; constructor(type: string, init: { pointerId: number; pointerType: string }) { this.type = type; Object.assign(this, init); } }

let now = 0;
let TRO: Tro;
const flatPlan = vi.fn();
const sent: PE[] = [];
// план: пока на нём нет «ручки», pointercancel ничего не делает; с ручкой — как `up` у troWallGrab (отпускает, чистит drag, перерисовывает)
const svg = { closest: () => svg, dispatchEvent: (ev: PE) => { sent.push(ev); if (ev.type === "pointercancel" && TRO.drag) { TRO.drag = null; flatPlan(); } return true; } };
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const mk = (): { track: (e: Ev) => void; block: (e: Ev) => boolean; up: (e: Ev) => void } => new Function("TRO", "flatPlan", "performance", "PointerEvent", `${block}\nreturn {track: troTouchTrack, block: troTouchBlock, up: troTouchUp};`)(TRO, flatPlan, { now: () => now }, PE);
let h: ReturnType<typeof mk>;

const touch = (id: number): Ev => ({ pointerType: "touch", pointerId: id, target: svg });
const clean = (): Tro => ({ sel: null, room: null, pick: null, wall: null, ask: false, err: "", popOff: "", drag: null });
// палец ложится на план: сперва слушатель документа (track), потом троDown, который спрашивает block; true — выбор запрещён
const down = (e: Ev, select?: () => void): boolean => { h.track(e); const b = h.block(e); if (!b && select) select(); return b; };
const pickRoom = (id: string) => () => { TRO.room = id; TRO.ask = false; };
const grabWall = () => { TRO.wall = { piece: 1 }; TRO.drag = { h: "wall" }; };   // нажали у стены: кусок выбран и сразу «взят в руку»

beforeEach(() => { now = 1000; flatPlan.mockClear(); sent.length = 0; TRO = clean(); h = mk(); });

describe("щипок двумя пальцами не заканчивается выбором", () => {
  it("первый палец выбрал комнату; второй палец (щипок) откатывает выбор и перерисовывает план", () => {
    expect(down(touch(1), pickRoom("bedroom"))).toBe(false);   // первое касание — обычное, troDown выберет
    expect(TRO.room).toBe("bedroom");
    expect(down(touch(2), pickRoom("living"))).toBe(true);     // второе — щипок: выбора нет
    expect(TRO.room).toBeNull();
    expect(flatPlan).toHaveBeenCalledTimes(1);
  });

  it("щипок ПОПЕРЁК стены: первый палец у стены выбрал кусок и взял его, второй в соседней комнате — кусок отпущен без сдвига, выбора нет ни у стены, ни у комнаты", () => {
    expect(down(touch(1), grabWall)).toBe(false);
    expect(TRO.drag).not.toBeNull();
    now += 80;
    expect(down(touch(2), pickRoom("bedroom-1"))).toBe(true);
    expect(sent).toHaveLength(1);
    expect(sent[0]).toMatchObject({ type: "pointercancel", pointerId: 1, pointerType: "touch", __troSyn: 1 });   // отмена взятой правки
    expect(TRO.drag).toBeNull();
    expect(TRO.wall).toBeNull(); expect(TRO.room).toBeNull();
    // и сам щипок страницы после этого видит второй палец: drag снят до его слушателя
    expect(flatPlan).toHaveBeenCalled();
  });

  it("откатывается и ранее выбранный проём, и подтверждение «Спальня будет удалена…»", () => {
    TRO = Object.assign(clean(), { sel: "p|win1" }); h = mk();
    down(touch(1));
    TRO.room = "bedroom"; TRO.sel = null; TRO.ask = true; TRO.wall = { piece: 1 };
    expect(down(touch(2))).toBe(true);
    expect(TRO.sel).toBe("p|win1"); expect(TRO.room).toBeNull(); expect(TRO.ask).toBe(false); expect(TRO.wall).toBeNull();
  });

  it("палец давно тянет стену (больше 500 мс) — это не щипок: тягу не обрываем, но второй палец ничего не выбирает", () => {
    down(touch(1), grabWall);
    now += 2000;
    expect(down(touch(2), pickRoom("bedroom-1"))).toBe(true);
    expect(sent).toHaveLength(0); expect(TRO.drag).not.toBeNull(); expect(TRO.room).toBeNull();
  });

  it("пока хоть один палец на плане и ещё 350 мс после — новые касания ничего не выбирают", () => {
    down(touch(1)); down(touch(2));
    h.up(touch(1));
    now += 5000;                               // один палец держат долго
    expect(down(touch(3))).toBe(true);
    h.up(touch(2)); h.up(touch(3));
    now += 349;
    expect(down(touch(4))).toBe(true);         // сразу после жеста — всё ещё щипок
    h.up(touch(4));
  });

  it("через 350 мс после отпускания последнего пальца обычное касание выбирает как раньше", () => {
    down(touch(1)); down(touch(2)); h.up(touch(1)); h.up(touch(2));
    now += 351;
    expect(down(touch(5), pickRoom("kitchen"))).toBe(false);
    h.up(touch(5));
    expect(TRO.room).toBe("kitchen");
  });

  it("служебная отмена (__troSyn) не считается отпусканием пальца: первый палец остаётся в жесте", () => {
    down(touch(1), grabWall); now += 50; down(touch(2));
    h.up({ pointerType: "touch", pointerId: 1, __troSyn: 1 });
    h.up(touch(2));                            // настоящий pointerup второго
    now += 100;
    expect(down(touch(6))).toBe(true);         // палец 1 ещё на плане → жест не закончен
  });

  it("одиночный тап и касание вне плана работают как раньше", () => {
    expect(down(touch(1), pickRoom("hall"))).toBe(false); h.up(touch(1));
    expect(TRO.room).toBe("hall"); expect(flatPlan).not.toHaveBeenCalled();
    now += 5000;
    const mimo: Ev = { pointerType: "touch", pointerId: 9, target: { closest: () => null } };   // панель, кнопка
    h.track(mimo); h.track({ ...mimo, pointerId: 10 });
    expect(h.block(mimo)).toBe(false);
  });

  it("палец, у которого pointerup потерялся, не запирает правку навсегда (8 с)", () => {
    down(touch(1)); down(touch(2));            // обоим pointerup не пришёл
    now += 9000;
    expect(down(touch(3))).toBe(false);
  });
});

describe("подключение к странице", () => {
  it("слушатель касаний — на документе в фазе перехвата (раньше щипка страницы); troDown первой строкой спрашивает troTouchBlock; строка Z52 цела", () => {
    expect(html).toContain("document.addEventListener('pointerdown',troTouchTrack,true);");
    expect(html).toContain("function troDown(svg,e){\n  if(troTouchBlock(e))return;");
    expect(html).toContain("if(areaOn()&&!areaYield()&&areaAt(svg,e))return; e.preventDefault(); troDown(svg,e);");
    expect(html).toContain("document.addEventListener('pointerup',troTouchUp,true); document.addEventListener('pointercancel',troTouchUp,true);");
  });
  it("порядок: наш слушатель стоит в файле раньше слушателя щипка страницы, а тот не принимает служебную отмену за отпускание", () => {
    expect(html.indexOf("document.addEventListener('pointerdown',troTouchTrack,true);")).toBeLessThan(html.indexOf("var up=function(e){ if(e.__troSyn)return; FSP.delete(e.pointerId);"));
    expect(html).toContain("var up=function(e){ if(e.__troSyn)return; FSP.delete(e.pointerId);");
  });
});
