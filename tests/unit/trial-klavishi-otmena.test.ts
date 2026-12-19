import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z62: горячие клавиши правки плана — Ctrl+Z «↶», Ctrl+Y / Ctrl+Shift+Z «↷» (на маке Cmd). Код — прямо из `flat215-demo/index.html`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("function troKeyUndo(e){"), b = html.indexOf("document.addEventListener('keydown',troKeyUndo,true);");
if (a < 0 || b < a) throw new Error("в странице нет troKeyUndo");
const SRC = html.slice(a, b);

type Tro = { on: boolean; busy?: boolean; drag?: unknown; hist: number[]; redo: number[]; loose?: boolean };
function stand(o: Partial<Tro> = {}, opts: { trial?: boolean; modal?: boolean } = {}) {
  const log: string[] = [];
  const TRO: Tro = { on: true, hist: [1], redo: [1], ...o };
  const env = {
    TRO, TRIAL: () => opts.trial !== false, troCanUndo: () => TRO.hist.length > 0 || !!TRO.loose, troUndo: () => log.push("undo"), troRedo: () => log.push("redo"),
    document: { querySelector: () => (opts.modal ? {} : null) },
  };
  const fn = new Function(...Object.keys(env), `${SRC}; return troKeyUndo;`)(...Object.values(env)) as (e: unknown) => boolean;
  const press = (init: { code?: string; key?: string; ctrlKey?: boolean; metaKey?: boolean; shiftKey?: boolean; altKey?: boolean }, target: unknown = { tagName: "BODY" }) => {
    const e = { target, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { log.push("stop"); }, ...init };
    return { handled: fn(e), prevented: e.defaultPrevented };
  };
  return { TRO, log, press };
}

describe("Z62 · Ctrl+Z / Ctrl+Y / Ctrl+Shift+Z = кнопки ↶ ↷", () => {
  it("Ctrl+Z — назад, Ctrl+Y и Ctrl+Shift+Z — вперёд; на маке Cmd; русская раскладка (по коду клавиши)", () => {
    const s = stand();
    expect(s.press({ code: "KeyZ", key: "z", ctrlKey: true })).toEqual({ handled: true, prevented: true });
    expect(s.press({ code: "KeyY", key: "y", ctrlKey: true }).handled).toBe(true);
    expect(s.press({ code: "KeyZ", key: "Z", ctrlKey: true, shiftKey: true }).handled).toBe(true);
    expect(s.press({ code: "KeyZ", key: "z", metaKey: true }).handled).toBe(true);
    expect(s.press({ code: "KeyZ", key: "я", ctrlKey: true }).handled).toBe(true);
    expect(s.log.filter((x) => x !== "stop")).toEqual(["undo", "redo", "redo", "undo", "undo"]);
  });
  it("не срабатывает: без Ctrl/Cmd, с Alt, другая клавиша, в поле ввода, при окне, при перетаскивании и «Сохраняю…», режим выкл., не /try", () => {
    const no = (s: ReturnType<typeof stand>, init: Parameters<ReturnType<typeof stand>["press"]>[0] = { code: "KeyZ", ctrlKey: true }, target?: unknown) => {
      expect(s.press(init, target)).toEqual({ handled: false, prevented: false }); expect(s.log).toEqual([]);
    };
    no(stand(), { code: "KeyZ" });
    no(stand(), { code: "KeyZ", ctrlKey: true, altKey: true });
    no(stand(), { code: "KeyX", ctrlKey: true });
    for (const tag of ["INPUT", "TEXTAREA", "SELECT"]) no(stand(), undefined, { tagName: tag });
    no(stand(), undefined, { tagName: "DIV", isContentEditable: true });
    no(stand({}, { modal: true }));
    no(stand({ drag: {} }));
    no(stand({ busy: true }));
    no(stand({ on: false }));
    no(stand({}, { trial: false }));
  });
  it("нечего отменять / повторять — не перехватывает клавишу (кнопка тоже серая)", () => {
    no2(stand({ hist: [] }), { code: "KeyZ", ctrlKey: true });
    no2(stand({ redo: [] }), { code: "KeyY", ctrlKey: true });
    no2(stand({ redo: [] }), { code: "KeyZ", ctrlKey: true, shiftKey: true });
    const s = stand({ hist: [] });
    expect(s.press({ code: "KeyY", ctrlKey: true }).handled).toBe(true);   // вперёд есть что — работает
    expect(stand({ hist: [], loose: true }).press({ code: "KeyZ", ctrlKey: true }).handled).toBe(true);   // журнал пуст, но висит новая стена — Ctrl+Z её снимает (Z81)
    function no2(t: ReturnType<typeof stand>, init: Parameters<ReturnType<typeof stand>["press"]>[0]) {
      expect(t.press(init)).toEqual({ handled: false, prevented: false }); expect(t.log).toEqual([]);
    }
  });
  it("обработчик навешен на документ в фазе перехвата", () => {
    expect(html).toContain("document.addEventListener('keydown',troKeyUndo,true);");
  });
});
