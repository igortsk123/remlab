import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z40 (владелец TG 6393): выделенная стена или проём — удаляются клавишей Delete / Backspace, как кнопкой «Удалить» (сперва вопрос, потом удаление);
// не в поле ввода, не с Ctrl/Cmd/Alt, не при окне/перетаскивании/сохранении. Код — прямо из `flat215-demo/index.html`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("function troKeyDel(e){"), b = html.indexOf("document.addEventListener('keydown',troKeyDel,true);");
if (a < 0 || b < a) throw new Error("в странице нет troKeyDel");
const SRC = html.slice(a, b);

type Tro = { on: boolean; busy?: boolean; drag?: unknown; ask?: boolean; sel: string | null; ops: Record<string, { removed?: boolean }>; wall: null | { piece?: unknown; delta?: number } };
function stand(o: Partial<Tro> = {}, opts: { trial?: boolean; modal?: boolean } = {}) {
  const log: string[] = [];
  const TRO: Tro = { on: true, sel: "k", ops: { k: {} }, wall: null, ask: false, ...o };
  const env = {
    TRO, TRIAL: () => opts.trial !== false, flatPlan: () => log.push("flatPlan"), troPieceDelete: () => log.push("piece"), troNwSel: () => false, troRoomSel: () => null, troRoomBlock: () => false, troRoomDel: () => log.push("room"), troNwDel: () => log.push("nw"), troDel: () => log.push("del"),
    document: { querySelector: () => (opts.modal ? {} : null) },
  };
  const fn = new Function(...Object.keys(env), `${SRC}; return troKeyDel;`)(...Object.values(env)) as (e: unknown) => boolean;
  const press = (key: string, target: unknown = { tagName: "BODY" }, mods: Record<string, boolean> = {}) => {
    const e = { key, target, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() { log.push("stop"); }, ...mods };
    return { handled: fn(e), prevented: e.defaultPrevented };
  };
  return { TRO, log, press };
}

describe("Delete / Backspace удаляют выделенное (Z40)", () => {
  it("проём: первое нажатие — вопрос «Удалить?» (как кнопка), второе — удаляет; Backspace то же", () => {
    for (const key of ["Delete", "Backspace"]) {
      const s = stand();
      expect(s.press(key)).toEqual({ handled: true, prevented: true }); expect(s.TRO.ask).toBe(true); expect(s.log).toContain("flatPlan"); expect(s.log).not.toContain("del");
      expect(s.press(key).handled).toBe(true); expect(s.log).toContain("del"); expect(s.log).not.toContain("piece");
    }
  });
  it("кусок стены: так же, но удаляется кусок (troPieceDelete), а не проём", () => {
    const s = stand({ sel: null, wall: { piece: { len: 440 } } });
    s.press("Delete"); expect(s.TRO.ask).toBe(true); expect(s.log).not.toContain("piece");
    s.press("Delete"); expect(s.log).toContain("piece"); expect(s.log).not.toContain("del");
  });
  it("не срабатывает: в поле ввода, с Ctrl/Cmd/Alt, другая клавиша, нечего удалять, режим выкл., идёт сохранение/перетаскивание, открыто окно, не /try", () => {
    const no = (s: ReturnType<typeof stand>, key = "Delete", target: unknown = { tagName: "BODY" }, mods: Record<string, boolean> = {}) => {
      const r = s.press(key, target, mods); expect(r).toEqual({ handled: false, prevented: false }); expect(s.log).toEqual([]);
    };
    for (const tag of ["INPUT", "TEXTAREA", "SELECT"]) no(stand(), "Delete", { tagName: tag });
    no(stand(), "Backspace", { tagName: "DIV", isContentEditable: true });
    no(stand(), "Delete", { tagName: "BODY" }, { ctrlKey: true }); no(stand(), "Delete", { tagName: "BODY" }, { metaKey: true }); no(stand(), "Delete", { tagName: "BODY" }, { altKey: true });
    no(stand(), "a"); no(stand(), "Escape");
    no(stand({ sel: null })); no(stand({ ops: { k: { removed: true } } })); no(stand({ sel: null, wall: { piece: {}, delta: 20 } }));   // нечего удалять / кусок ещё тянут
    no(stand({ on: false })); no(stand({ busy: true })); no(stand({ drag: {} }));
    no(stand({}, { modal: true })); no(stand({}, { trial: false }));
  });
  it("слушатель стоит на документе в захвате, рядом с кнопкой «Удалить»; Esc и прочие клавиши не затронуты", () => {
    expect(html).toContain("document.addEventListener('keydown',troKeyDel,true);");
    expect(html).toContain("a==='del'){TRO.ask=true; flatPlan();}");                        // кнопка — прежняя, тот же путь вопроса
  });
});
