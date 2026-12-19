import { readFileSync } from "node:fs";
import { describe, expect, it, vi } from "vitest";

// Z81 (p7, телефон): «+ Стена» — линия, не дошедшая до другой стены, в журнал не попадает: ↶ была серой, а «Сохранить» закрыт («Достройте новую стену»).
// Теперь ↶ (и Ctrl+Z) снимает такую «висящую» линию. Код — прямо из `flat215-demo/index.html`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("const troNwLoose="), b = html.indexOf("function troRedo(");
if (a < 0 || b < a) throw new Error("в странице нет troNwLoose/troUndo");
const SRC = html.slice(a, b);

type Nw = { ok?: boolean; d?: number; wait?: boolean; snapped?: boolean };
type Tro = { busy?: boolean; drag?: unknown; hist: string[]; redo: string[]; nw: Nw | null; err: string; ask: boolean };
function stand(o: Partial<Tro> = {}) {
  const TRO: Tro = { hist: [], redo: [], nw: null, err: "", ask: false, ...o };
  const flatPlan = vi.fn(), troRestore = vi.fn();
  const env = { TRO, flatPlan, troRestore, troState: () => "now" };
  const f = new Function(...Object.keys(env), `${SRC}; return {troUndo, troCanUndo, troNwLoose};`)(...Object.values(env)) as { troUndo: () => void; troCanUndo: () => boolean; troNwLoose: () => boolean };
  return { TRO, flatPlan, troRestore, ...f };
}
const loose: Nw = { ok: false, d: 120 };   // линия проведена, до стены не дошла

describe("«висящая» новая стена снимается ↶", () => {
  it("журнал пуст, линия висит: ↶ доступна и убирает линию, журнал не трогает", () => {
    const s = stand({ nw: { ...loose }, err: "nw_dangle" });
    expect(s.troCanUndo()).toBe(true);
    s.troUndo();
    expect(s.TRO.nw).toBeNull(); expect(s.TRO.err).toBe("");
    expect(s.flatPlan).toHaveBeenCalledTimes(1); expect(s.troRestore).not.toHaveBeenCalled();
    expect(s.TRO.redo).toEqual([]);
    expect(s.troCanUndo()).toBe(false);          // дальше ↶ снова серая, пока нет записей
  });

  it("есть записи и висит линия: первый ↶ снимает линию, второй — откатывает прежнюю правку", () => {
    const s = stand({ hist: ["h1"], nw: { ...loose } });
    s.troUndo();
    expect(s.TRO.nw).toBeNull(); expect(s.troRestore).not.toHaveBeenCalled(); expect(s.TRO.hist).toEqual(["h1"]);
    s.troUndo();
    expect(s.troRestore).toHaveBeenCalledWith("h1"); expect(s.TRO.hist).toEqual([]); expect(s.TRO.redo).toEqual(["now"]);
  });

  it("готовая стена (ok) и линия, которую ещё ведут (drag, ждём второй щелчок, длина 0) — не «висящие»: ↶ серая, как раньше", () => {
    expect(stand({ nw: { ok: true, d: 120 } }).troCanUndo()).toBe(false);
    expect(stand({ nw: { ...loose }, drag: { h: "nw" } }).troCanUndo()).toBe(false);
    expect(stand({ nw: { ...loose, wait: true } }).troCanUndo()).toBe(false);
    expect(stand({ nw: { ok: false, d: 0 } }).troCanUndo()).toBe(false);
    expect(stand().troCanUndo()).toBe(false);
  });

  it("линия, взятая из готовых (snapped), уже записана в журнал: обычный ↶ возвращает прежнее состояние, линия не просто стирается", () => {
    const s = stand({ hist: ["h1"], nw: { ...loose, snapped: true } });
    expect(s.troNwLoose()).toBe(false);
    s.troUndo();
    expect(s.troRestore).toHaveBeenCalledWith("h1");
  });

  it("идёт сохранение — ↶ не действует", () => {
    const s = stand({ busy: true, nw: { ...loose } });
    s.troUndo();
    expect(s.TRO.nw).not.toBeNull(); expect(s.flatPlan).not.toHaveBeenCalled();
  });
});

describe("подключение к странице", () => {
  it("кнопка ↶ серая по troCanUndo, а не только по длине журнала; Ctrl+Z — тоже", () => {
    expect(html).toContain("data-tr-op=\"undo\" aria-label=\"${T('Назад','Undo')}\"${off}${troCanUndo()?'':' disabled'}>");
    expect(html).toContain("if(!(redo?TRO.redo.length:troCanUndo()))return false;");
  });
});
