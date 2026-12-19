import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Телефон 375×667, полноэкранная правка плана: всплывающая «Удалить» не должна уходить под нижнюю панель (T-20261218-udalit-pod-panelyu).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const fnBody = (name: string): string => {
  const a = html.indexOf(`function ${name}(`);
  let d = 0;
  for (let i = html.indexOf("{", a); i < html.length; i++) {
    if (html[i] === "{") d++;
    if (html[i] === "}" && --d === 0) return html.slice(a, i + 1);
  }
  return "";
};
// eslint-disable-next-line @typescript-eslint/no-explicit-any
const fit = new Function(`${fnBody("troPopFit")}\nreturn troPopFit;`)() as (lowY: number, topY: number, h: number, vTop: number, vBot: number) => number;

const VH = 667, HEAD = 56, BAR = 140, H = 44;   // экран, липкая шапка, нижняя панель правки, высота плашки
const vTop = HEAD, vBot = VH - BAR;             // видимая часть: 56…527

describe("плашка внутри видимой части экрана (375×667)", () => {
  it("элемент у самого низа видимой части: прежняя мерка по высоте экрана оставляла плашку под панелью — теперь она над элементом", () => {
    const lowY = 500, topY = 470;
    expect(lowY + H + 6 <= VH).toBe(true);                       // старое условие считало, что внизу место есть
    const y = fit(lowY, topY, H, vTop, vBot);
    expect(y).toBe(topY - H);
    expect(y + H).toBeLessThanOrEqual(vBot);
  });

  it("место под элементом есть — плашка вплотную под ним", () => {
    expect(fit(200, 170, H, vTop, vBot)).toBe(200);
  });

  it("ни снизу, ни сверху не помещается — прижата в видимую часть, ни одним краем не уходит под панель или шапку", () => {
    const pairs: [number, number][] = [[300, 90], [520, 80], [600, 60], [40, 20], [700, 650]];
    for (const [lowY, topY] of pairs) {
      const y = fit(lowY, topY, H, vTop, vBot);
      expect(y).toBeGreaterThanOrEqual(vTop);
      expect(y + H).toBeLessThanOrEqual(vBot);
    }
  });

  it("любое положение элемента по высоте: плашка целиком в видимой части", () => {
    for (let lowY = -50; lowY <= 800; lowY += 7) {
      const y = fit(lowY, lowY - 30, H, vTop, vBot);
      expect(y).toBeGreaterThanOrEqual(vTop);
      expect(y + H).toBeLessThanOrEqual(vBot);
    }
  });
});

describe("окно «Вы уверены?» на телефоне 375×667 (T-20261218-udalit-pod-panelyu-2)", () => {
  const rule = html.split("\n").find((l) => /^body:has\(\.tr-op-modal\)/.test(l)) ?? "";
  it("пока окно открыто, нижняя панель правки (.tr-ob, .pg-two>.tr-pd) невидима и не ловит касания — кнопки окна не закрыты", () => {
    expect(rule).toContain("body:has(.tr-op-modal) .tr-ob");
    expect(rule).toContain("body:has(.tr-op-modal) .pg-two>.tr-pd");
    expect(rule).toContain("visibility:hidden");
    expect(rule).toContain("pointer-events:none");
  });
  it("окно — на весь экран, коробка по центру (при 667 это y≈243…423); нижняя часть попадает под панель, поэтому панель и скрыта", () => {
    expect(html).toMatch(/\.tr-op-pop\.tr-op-modal\{position:fixed;inset:0;[^}]*align-items:center;justify-content:center/);
    const boxTop = VH / 2 - 90, boxBottom = VH / 2 + 90;   // коробка ≈ 180 px: вопрос в 3 строки + кнопки
    expect(boxTop).toBeGreaterThan(HEAD);
    const PANEL_TOP = 321;                                  // верх панели в режиме «Вручную» на кадре p7
    expect(boxBottom).toBeGreaterThan(PANEL_TOP);           // без правила кнопки (y 348–384) уходили под панель
  });
});

describe("видимая часть: панель правки выше половины экрана (Z81, z47-017, 375×667)", () => {
  const rectOf = (top: number, bottom: number) => ({ width: 375, height: bottom - top, top, bottom });
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  const area = (els: { cls: string; top: number; bottom: number }[]): { t: number; b: number } => new Function("document", "getComputedStyle", "innerHeight", `${fnBody("troVisArea")}\nreturn troVisArea();`)(
    { querySelectorAll: () => els.map((e) => ({ e, getBoundingClientRect: () => rectOf(e.top, e.bottom) })) },
    (n: { e: unknown }) => ({ position: n.e ? "fixed" : "" }), VH);
  it("панель от 321 до низа экрана: верх видимой части — 321, а не весь экран (прежняя мерка «верх ≥ половины высоты» её не видела)", () => {
    const va = area([{ cls: "hm-hd", top: 0, bottom: 56 }, { cls: "tr-ob", top: 321, bottom: VH }]);
    expect(va).toEqual({ t: 56, b: 321 });
  });
  it("плашка «Удалить» у куска стены внизу (z47-017: низ был 337 > 321) целиком над панелью", () => {
    const va = area([{ cls: "hm-hd", top: 0, bottom: 56 }, { cls: "tr-ob", top: 321, bottom: VH }]);
    const y = fit(274, 246, H, va.t, va.b);
    expect(y + H).toBeLessThanOrEqual(va.b);
    expect(y).toBeGreaterThanOrEqual(va.t);
  });
});

describe("правило общее для всех плашек правки", () => {
  it("видимая часть берётся из липких шапки и нижней панели (.tr-ob, .tr-pd), а не из innerHeight", () => {
    const va = fnBody("troVisArea");
    expect(va).toContain(".hm-hd,.tr-ob,.pg-two>.tr-pd");
    expect(va).toContain("getBoundingClientRect()");
  });

  it("troPopup ставит плашку через troPopFit и troVisArea — одна на дверь, проём, стену, комнату и «Удалить»", () => {
    const pop = fnBody("troPopup");
    expect(pop).toContain("troPopFit(lowY,topY,h,va.t,va.b)");
    expect(pop).toContain("troVisArea()");
    expect(pop).not.toContain("<=innerHeight");
  });
});
