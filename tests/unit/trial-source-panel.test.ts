import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import { editorLimits } from "@/lib/trial/tour-page";

// Панель «2D-планировка» на /try (T-20261130-2d-otkat, совет 115 § 2.2; живой случай bWQn3SF1: превью 23×17 → тёмный прямоугольник).
// ОДНО решение — `trSrcMode` в `index.html` (блок TRED PURE): вырезы превью, если они есть, картинка ≥ `source_min_px` и открылась; иначе лист целиком;
// PDF и «лист не открылся» — колонки нет. Порог — `tools/scout/rules/plan-editor.json:source_min_px`, второго числа нет.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const L = (head ? new Function("window", `${head}\n;return {TRED_DEF: TRED_DEF, tredLim: tredLim, trSrcMode: typeof trSrcMode==='undefined'?undefined:trSrcMode};`)({}) : {}) as Record<string, any>;

const crops = [{ panel: "p0", sheet: [5, 491, 23, 17], at: [0, 0, 23, 17] }];
const lim = { source_min_px: PLAN_EDITOR.source_min_px };

describe("панель «2D-планировка»: что показывать", () => {
  it("порог в json с _why, на странице тот же (запасное значение и подстановка сервера)", () => {
    expect(PLAN_EDITOR.source_min_px).toBe(200);
    expect(String((PLAN_EDITOR as Record<string, unknown>)._source_min_px).length).toBeGreaterThan(40);
    expect(L.TRED_DEF?.source_min_px).toBe(PLAN_EDITOR.source_min_px);
    expect(editorLimits().source_min_px).toBe(PLAN_EDITOR.source_min_px);
    expect(L.tredLim?.({}).source_min_px).toBe(PLAN_EDITOR.source_min_px);
    expect(L.tredLim?.({ __TOUR_EDITOR: { source_min_px: 300 } }).source_min_px).toBe(300);
  });
  it("23×17 (bWQn3SF1) → лист целиком", () => {
    expect(L.trSrcMode({ w: 23, h: 17, crops, pdf: false }, lim, {})).toBe("sheet");
  });
  it("800×600 → вырезы превью (исходник)", () => {
    expect(L.trSrcMode({ w: 800, h: 600, crops, pdf: false }, lim, {})).toBe("crop");
    expect(L.trSrcMode({ w: 200, h: 5000, crops, pdf: false }, lim, {})).toBe("crop");       // граница: ровно порог — можно
    expect(L.trSrcMode({ w: 199, h: 900, crops, pdf: false }, lim, {})).toBe("sheet");
  });
  it("превью не открылось → лист; лист не открылся тоже → колонки нет", () => {
    expect(L.trSrcMode({ w: 800, h: 600, crops, pdf: false }, lim, { crop: true })).toBe("sheet");
    expect(L.trSrcMode({ w: 800, h: 600, crops, pdf: false }, lim, { crop: true, sheet: true })).toBe("none");
  });
  it("превью нет (новые задания: обрезок не сохранён) → лист; PDF без превью и без данных → колонки нет", () => {
    expect(L.trSrcMode({ w: 562, h: 1000, crops: [], pdf: false }, lim, {})).toBe("sheet");
    expect(L.trSrcMode({ w: 23, h: 17, crops, pdf: true }, lim, {})).toBe("none");
    expect(L.trSrcMode(undefined, lim, {})).toBe("none");
  });
  it("страница: решение одно — загрузка и рисование берут `trSrcNow`, `TR_SRC.bad` и прямой разбор `S.crops` в них не остались", () => {
    const load = cut("function trSrcLoad(){", "\n}\n"), plan = cut("function trSrcPlan(box,svg,edit){", "\n}\n");
    expect(load).toContain("trSrcNow()");
    expect(plan).toContain("trSrcNow()");
    expect(html).not.toContain("TR_SRC.bad");
    expect(plan).not.toContain("S.w<");
  });
});

// T-20261207-10 (владелец 07.12, TG 3960): обычный вид — только вектор. Исполняем настоящие `TR_SRC_SHOW` и `trSrcPlan` из страницы.
describe("тур: лист загрузившего рядом с планом выключен", () => {
  const decl = /const TR_SRC_SHOW=(true|false);/.exec(html)?.[0] ?? "";
  const plan = `${cut("function trSrcPlan(box,svg,edit){", "\n}\n")}\n}`;
  // агент с листом (`mode` = crop): всё, что `trSrcPlan` делает после выключателя, начинается с загрузки листа
  const loads = (show: string): number => {
    let n = 0;
    const stop = new Error("stop");
    const run = new Function("D", "TR_EN", "trSrcNow", "trEditable", "trSrcLoad", `${show}\n${plan}\nreturn trSrcPlan;`)(
      { trial: { source: {} }, plan: {} }, () => false, () => "crop", () => true, () => { n += 1; throw stop; }) as (b: unknown, s: unknown, e: boolean) => void;
    try { run({}, {}, false); } catch (e) { if (e !== stop) throw e; }
    return n;
  };
  it("выключатель в странице стоит и выключен", () => {
    expect(decl).toBe("const TR_SRC_SHOW=false;");
  });
  it("выключен — лист не качается и колонка не строится; контроль: включён — код колонки идёт", () => {
    expect(loads(decl)).toBe(0);
    expect(loads("const TR_SRC_SHOW=true;")).toBe(1);
  });
});
