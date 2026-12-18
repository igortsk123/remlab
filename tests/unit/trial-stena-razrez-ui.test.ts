import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { editorLimits } from "@/lib/trial/tour-page";

// Z44 К9 · режим «Стена» на странице: точки новой стены, что рядом (комната под началом, до стены N см, липнет ли), подсказки RU/EN, кнопки полосы и отправка `split`.
// Настоящий код страницы (блок `troNw*`), вокруг — заглушки: `TRO`/`TRG`/`tcfKidOf`.
const html = readFileSync(process.env.REDAKTOR_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const pure = cut("const TRE_TXT={", "const TRE_KEY=");
const polyOf = cut("function trPolyOf(r){", "\n");
const nwSrc = cut("const troNwOn=", "function troNwBase");

type Anyf = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any
function load(over: { en?: boolean; tro?: Anyf; kid?: (id: string) => unknown; on?: boolean } = {}): Anyf {
  const body = `${pure}\n${polyOf}\n${nwSrc}\n;return {TRED,troNwPt,troNwSense,troNwInfo,troNwBad,troNwSel,troNwOn};`;
  const TRO = Object.assign({ nw: null, nwMode: false, drag: null }, over.tro);
  return new Function("window", "TRO", "TRG", "z44StenaOn", "z44Tab", "TR_EN", "tcfKidOf", body)(
    { __TOUR_EDITOR: editorLimits() }, TRO, { cuts: [] }, () => over.on !== false, () => "m", () => !!over.en, over.kid ?? (() => null)) as Anyf;
}
const room = (id: string, x: number, y: number, w: number, d: number) => ({ id, bbox: { x, y, w, d }, contour: [] as number[][] });
const ROOMS = [room("a", 0, 0, 400, 300), room("b", 400, 0, 400, 300)];

describe("К9 · режим «Стена» на странице", () => {
  it("код блока найден", () => { expect(nwSrc.length).toBeGreaterThan(500); expect(pure.length).toBeGreaterThan(500); });
  it("troNwPt: горизонтальная стена ('y') уходит по y, вертикальная — по x; начало — на самой стене", () => {
    const P = load();
    expect(P.troNwPt({ axis: "y", pos: 0, at: 200, d: 300 }, 0)).toEqual([200, 0]);
    expect(P.troNwPt({ axis: "y", pos: 0, at: 200, d: 300 }, 1)).toEqual([200, 300]);
    expect(P.troNwPt({ axis: "x", pos: 400, at: 100, d: -150 }, 1)).toEqual([250, 100]);
  });
  it("troNwSense: комната под началом, до стены 20 см — липнет (≤ предела), 120 см — только подсказка «до стены»", () => {
    const P = load();
    const near = { axis: "y", pos: 0, at: 200, d: 280 } as Anyf;
    P.troNwSense(near, ROOMS);
    expect(near.of).toBe("a");
    expect(near.near?.dist).toBeCloseTo(20, 5);
    expect(near.snapTo?.d).toBe(300);
    const far = { axis: "y", pos: 0, at: 200, d: 180 } as Anyf;
    P.troNwSense(far, ROOMS);
    expect(far.of).toBe("a");
    expect(far.near?.dist).toBeCloseTo(120, 5);
    expect(far.snapTo).toBeNull();
  });
  it("troNwSense: часть Б — kid; без длины ничего не считает", () => {
    const P = load({ kid: (id) => (id === "a" ? { name: "Кабинет" } : null) });
    const nw = { axis: "y", pos: 0, at: 200, d: 280 } as Anyf;
    P.troNwSense(nw, ROOMS);
    expect(nw.kid).toBe(true);
    const z = { axis: "y", pos: 0, at: 200, d: 0 } as Anyf;
    P.troNwSense(z, ROOMS);
    expect(z.of).toBeNull();
  });
  it("подсказки RU и EN: режим без линии, ведут, готова, висит", () => {
    const ru = load({ tro: { nwMode: true } });
    expect(ru.troNwInfo()).toBe("Нажмите там, где начинается стена, и проведите линию — или щёлкните ещё раз там, где она кончается.");
    const en = load({ en: true, tro: { nwMode: true } });
    expect(en.troNwInfo()).toBe("Tap where the wall starts, then drag the line — or tap again where it ends.");
    const drag = load({ tro: { drag: { h: "nw" }, nw: { d: 0 } } });
    expect(drag.troNwInfo()).toContain("Ведите линию");
    expect(load({ tro: { nw: { d: 0, wait: true } } }).troNwInfo()).toContain("Щёлкните там, где стена кончается");
    expect(load({ en: true, tro: { nw: { d: 0, wait: true } } }).troNwInfo()).toContain("Tap where the wall ends");
    expect(load({ tro: { nw: { d: 180, wait: true, snapTo: null } } }).troNwInfo()).toContain("где щёлкнете");
    expect(load({ tro: { nw: { d: 300, ok: true, wait: true } } }).troNwSel()).toBe(false);
    const snap = load({ tro: { drag: { h: "nw" }, nw: { d: 280, snapTo: { dist: 20 } } } });
    expect(snap.troNwInfo()).toBe("До стены 20 см — конец притянется.");
    const free = load({ en: true, tro: { drag: { h: "nw" }, nw: { d: 180, snapTo: null } } });
    expect(free.troNwInfo()).toContain("More than");
    expect(load({ tro: { nw: { d: 300, ok: true } } }).troNwInfo()).toContain("Дотянулась");
    expect(load({ tro: { nw: { d: 300, ok: false } } }).troNwInfo()).toContain("где отпустили");
  });
  it("«висящая» стена блокирует сохранение; готовая и выбранная — можно удалить; выключенная вкладка — режима нет", () => {
    expect(load({ tro: { nw: { d: 300, ok: false } } }).troNwBad()).toBe(true);
    expect(load({ tro: { nw: { d: 300, ok: true } } }).troNwBad()).toBe(false);
    expect(load({ tro: { nw: { d: 300, ok: true } } }).troNwSel()).toBe(true);
    expect(load({ tro: { nw: { d: 300, ok: true }, drag: { h: "nw" } } }).troNwSel()).toBe(false);
    expect(load({ on: false, tro: { nw: { d: 300, ok: true } } }).troNwSel()).toBe(false);
  });
  it("страница: кнопка «Стена» первой в ряду и только за таб-флагом; отправка split в исходных координатах; сохранение закрыто у «висящей»", () => {
    expect(html).toContain("(z44StenaOn()?`<button class=\"p\" type=\"button\" data-tr-nw aria-pressed=\"${!!TRO.nwMode}\"${off}>+ ${T('Стена','Wall')}</button>`:'')+add('window')");
    expect(html).toContain("split:{line:[tcfUnmap(pnl,troNwPt(cut,0)),tcfUnmap(pnl,troNwPt(cut,1))], names:[nmA, cut.name]}");
    expect(html).toContain("request_id:cut.req, room:cut.of");
    expect(html).toContain("data-tr-op=\"save\"${TRO.busy||!n||troNwBad()?' disabled':''}");
    expect(html).toContain("if(troNwBad()){TRO.err=TRO.nw.err||'nw_dangle'; return flatPlan();}");
    expect(html).toContain("TRO.err='wall_cut'");
    expect(html).toContain("Вы уверены, что хотите удалить новую стену?");
    expect(html).toContain("Are you sure you want to delete the new wall?");
    // блоки К6/К7 не тронуты
    expect(html).toContain("Z44 TABY");
    expect(html).toContain("Z44 RAMKI");
  });
});
