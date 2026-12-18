import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it, vi } from "vitest";

// Телефон, правка плана: щипок (два касания) ничего не выбирает — ни комнату, ни стену (T-20261218-shchipok-ne-vybor, p7).
// Код — прямо из `flat215-demo/index.html` (блок `TPG` перед `troDown`).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const i0 = html.indexOf("const TPG={"), i1 = html.indexOf("document.addEventListener('pointerup',troTouchUp", i0);
const block = i0 >= 0 && i1 > i0 ? html.slice(i0, i1) : "";

type Ev = { pointerType: string; pointerId: number };
type Tro = Record<string, unknown>;
let now = 0;
const flatPlan = vi.fn();
let TRO: Tro;
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const mk = (): { down: (e: Ev) => boolean; up: (e: Ev) => void } => new Function("TRO", "flatPlan", "performance", `${block}\nreturn {down: troTouchDown, up: troTouchUp};`)(TRO, flatPlan, { now: () => now });

const t = (id: number): Ev => ({ pointerType: "touch", pointerId: id });
const clean = (): Tro => ({ sel: null, room: null, pick: null, wall: null, ask: false, err: "", popOff: "", drag: null });

// имитация troDown: первый палец выбрал комнату под собой
const pickRoom = (id: string) => { TRO.room = id; TRO.ask = false; };

let h: ReturnType<typeof mk>;
beforeEach(() => { now = 1000; flatPlan.mockClear(); TRO = clean(); h = mk(); });

describe("щипок двумя пальцами не заканчивается выбором", () => {
  it("первый палец выбрал комнату; второй палец (щипок) откатывает выбор и перерисовывает план", () => {
    expect(h.down(t(1))).toBe(false);          // первое касание — обычное, троDown выберет
    pickRoom("bedroom");
    expect(h.down(t(2))).toBe(true);           // второе — щипок: выбора нет
    expect(TRO.room).toBeNull();
    expect(flatPlan).toHaveBeenCalledTimes(1);
  });

  it("откатывается и выбранная стена, и подтверждение «Спальня будет удалена…»", () => {
    TRO = Object.assign(clean(), { sel: "p|win1" }); h = mk();
    h.down(t(1));
    TRO.room = "bedroom"; TRO.sel = null; TRO.ask = true; TRO.wall = { piece: 1 };
    expect(h.down(t(2))).toBe(true);
    expect(TRO.sel).toBe("p|win1"); expect(TRO.room).toBeNull(); expect(TRO.ask).toBe(false); expect(TRO.wall).toBeNull();
  });

  it("пока хоть один палец на плане и ещё 350 мс после — новые касания ничего не выбирают", () => {
    h.down(t(1)); h.down(t(2));
    h.up(t(1));
    now += 5000;                               // один палец держат долго
    expect(h.down(t(3))).toBe(true);           // третье касание во время жеста
    h.up(t(2)); h.up(t(3));
    now += 349;
    expect(h.down(t(4))).toBe(true);           // сразу после жеста — всё ещё щипок
    h.up(t(4));
  });

  it("через 350 мс после отпускания последнего пальца обычное касание выбирает как раньше", () => {
    h.down(t(1)); h.down(t(2)); h.up(t(1)); h.up(t(2));
    now += 351;
    expect(h.down(t(5))).toBe(false);
    pickRoom("kitchen");
    h.up(t(5));
    expect(TRO.room).toBe("kitchen");
  });

  it("одиночный тап, мышь и тянущийся палец (ручка уже захвачена) работают как раньше", () => {
    expect(h.down(t(1))).toBe(false); pickRoom("hall"); h.up(t(1));
    expect(TRO.room).toBe("hall"); expect(flatPlan).not.toHaveBeenCalled();
    now += 5000;
    expect(h.down({ pointerType: "mouse", pointerId: 1 })).toBe(false);
    h.down(t(7)); TRO.drag = { h: "m" };
    expect(h.down(t(8))).toBe(false);          // тянут ручку — второй палец жестом не считается
  });

  it("палец, у которого pointerup потерялся, не запирает правку навсегда (8 с)", () => {
    h.down(t(1)); h.down(t(2));                // обоим pointerup не пришёл
    now += 9000;
    expect(h.down(t(3))).toBe(false);
  });
});

describe("подключение к странице", () => {
  it("troDown первой строкой спрашивает troTouchDown (нажатие на план по-прежнему идёт через обработчик Z52 без изменений); отпускание и отмена — на документе", () => {
    expect(html).toContain("function troDown(svg,e){\n  if(troTouchDown(e))return;");
    expect(html).toContain("if(areaOn()&&!areaYield()&&areaAt(svg,e))return; e.preventDefault(); troDown(svg,e);");   // строка Z52 цела
    expect(html).toContain("document.addEventListener('pointerup',troTouchUp,true); document.addEventListener('pointercancel',troTouchUp,true);");
  });
});
