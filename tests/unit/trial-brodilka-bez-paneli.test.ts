import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// БРОДИЛКА 3D ТУРА /try («Пройтись в 3D») БЕЗ ПАНЕЛИ ПРОВЕРОК (T-try-brodilka-bez-paneli; директор 29.11, ADR-0299: служебное прячем).
// Planwalk сам показывает «Issues: 0 errors, N warnings» (английский технический текст W102…) раскрытой панелью на ПК и значком «⚠ N» на телефоне;
// параметра «не показывать» у него нет, файл `public/vendor/planwalk/` не правим. Кнопка тура открывает окно сама и кладёт в его <head> стиль, прячущий панель и значок.
// Тест гоняет настоящий код страницы (функции вырезаны из index.html) на заглушках окна. КОНТРОЛЬ «минус»: `BRODILKA_PAGE=<index.html из базы 6f7dcf846>` — красный.
const html = readFileSync(process.env.BRODILKA_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const at = (from: string, to: string) => { const i = html.indexOf(from); if (i < 0) return ""; return html.slice(i, html.indexOf(to, i)); };

const hideSrc = at("const TR_WALK_HIDE=", "\n");
const openSrc = at("function trWalkOpen(a,e){", "\n  return false; }") + "\n  return false; }";
const htmlSrc = at("function trWalkHtml(){", "\n}\n");

type Child = { closed: boolean; location: { pathname: string }; document: { head: { appended: Array<{ id: string; textContent: string }>; appendChild: (s: { id: string; textContent: string }) => void } | null; getElementById: (id: string) => unknown; createElement: () => { id: string; textContent: string } } };

function world(o: { openReturns?: "child" | "null" | "throws" } = {}) {
  const appended: Array<{ id: string; textContent: string }> = [];
  const child: Child = {
    closed: false, location: { pathname: "blank" },
    document: { head: null, getElementById: (id) => appended.find((s) => s.id === id) ?? null, createElement: () => ({ id: "", textContent: "" }) },
  };
  const calls: string[] = [];
  let tick: (() => void) | null = null; let cleared = 0;
  const win = {
    open: (u: string) => { calls.push(u); if (o.openReturns === "throws") throw new Error("blocked"); return o.openReturns === "null" ? null : child; },
  };
  const stubs = {
    window: win,
    setInterval: (fn: () => void) => { tick = fn; return 1; }, clearInterval: () => { cleared++; },
  };
  const names = Object.keys(stubs);
  const api = new Function(...names, `${hideSrc}\n${openSrc}\nreturn {trWalkOpen, TR_WALK_HIDE};`)(...names.map((n) => (stubs as Record<string, unknown>)[n])) as {
    trWalkOpen: (a: { href: string }, e?: Record<string, unknown>) => boolean; TR_WALK_HIDE: string };
  const loadWalk = () => { child.location.pathname = "/vendor/planwalk/planwalk.html"; child.document.head = { appended, appendChild: (s) => { appended.push(s); } }; };
  return { api, child, calls, appended, loadWalk, runTick: () => tick?.(), cleared: () => cleared, hasTick: () => tick !== null };
}
const A = { href: "https://remont-lab.online/vendor/planwalk/planwalk.html?plan=X" };

describe("«Пройтись в 3D»: бродилка без панели проверок", () => {
  it("кнопка вызывает обработчик (`onclick`), ссылка и target остаются (запасной переход)", () => {
    expect(htmlSrc).toContain('onclick="return trWalkOpen(this,event)"');
    expect(htmlSrc).toContain('target="_blank"');
    expect(htmlSrc).toContain("trWalkHref()");
  });
  it("клик: окно открывается тем же адресом, обычный переход отменён; стиль ложится в <head> бродилки, как только она загрузилась", () => {
    const w = world();
    expect(w.api.trWalkOpen(A, { button: 0 })).toBe(false);
    expect(w.calls).toEqual([A.href]);
    w.runTick();                       // окно ещё пустое (about:blank) — стиля нет, ждём
    expect(w.appended).toHaveLength(0);
    expect(w.cleared()).toBe(0);
    w.loadWalk();
    w.runTick();                       // бродилка появилась — стиль положен, ожидание кончено
    expect(w.appended).toHaveLength(1);
    expect(w.appended[0]!.id).toBe("tr-nopanel");
    expect(w.appended[0]!.textContent).toBe(w.api.TR_WALK_HIDE);
    expect(w.cleared()).toBe(1);
  });
  it("стиль прячет и раскрытую панель (ПК), и значок «⚠ N» (телефон) — насовсем (`!important`)", () => {
    const css = world().api.TR_WALK_HIDE;
    expect(css).toMatch(/^\.pw-issues,\.pw-issues-btn\{display:none!important\}$/);
  });
  it("стиль дважды не кладётся", () => {
    const w = world(); w.api.trWalkOpen(A, {}); w.loadWalk(); w.runTick(); w.runTick();
    expect(w.appended).toHaveLength(1);
  });
  it("окно закрыто — ожидание снимается, ошибок нет", () => {
    const w = world(); w.api.trWalkOpen(A, {}); w.child.closed = true; w.runTick();
    expect(w.cleared()).toBe(1); expect(w.appended).toHaveLength(0);
  });
  it("Ctrl/Shift/средняя кнопка — обычный переход по ссылке (окно сами не открываем)", () => {
    for (const e of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { button: 1 }]) {
      const w = world(); expect(w.api.trWalkOpen(A, e)).toBe(true); expect(w.calls).toEqual([]);
    }
  });
  it("всплывающее окно заблокировано (null или ошибка) — обычный переход по ссылке", () => {
    for (const openReturns of ["null", "throws"] as const) {
      const w = world({ openReturns }); expect(w.api.trWalkOpen(A, {})).toBe(true); expect(w.hasTick()).toBe(false);
    }
  });
  it("классы, которые прячем, на месте в самом просмотрщике (обновление planwalk не должно их переименовать молча)", () => {
    const pw = readFileSync("public/vendor/planwalk/planwalk.html", "utf8");
    expect(pw).toContain('class:"pw-issues-btn"');
    expect(pw).toContain('class:"pw-issues",hidden');
  });
});
