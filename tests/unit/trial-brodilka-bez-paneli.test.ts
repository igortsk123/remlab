import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// БРОДИЛКА 3D ТУРА /try («Пройтись в 3D») БЕЗ ПАНЕЛИ ПРОВЕРОК — параметр адреса `?issues=0` (T-try-brodilka-issues-0; директор 29.11, ADR-0299: служебное прячем).
// Planwalk показывает «Issues: 0 errors, N warnings» (английский технический текст W102…) раскрытой панелью на ПК и значком «⚠ N» на телефоне.
// Способ ОДИН: кнопка тура добавляет к адресу `&issues=0`, просмотрщик сам не показывает панель и значок при любом способе открытия
// (обычный клик, Ctrl/Shift, «в новой вкладке», долгое нажатие, прямой переход по адресу). Прежний обход (стиль через window.open) удалён.
// Без параметра (страница владельца /check?o=, прямой planwalk.html на /demo) — панель как была.
// Браузера в тесте нет: страницу тура режем по тексту и гоняем её функции на заглушках; файл просмотрщика проверяем по тексту (минифицирован) —
// из него вырезаются сами правила показа (`ue`, `C.hidden`) и чтение параметра, и считаются на заданных значениях.
// КОНТРОЛЬ «минус»: `BRODILKA_PAGE=<index.html из базы 31cc40213>` и `BRODILKA_PW=<planwalk.html из базы>` — красный.
const html = readFileSync(process.env.BRODILKA_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const pw = readFileSync(process.env.BRODILKA_PW || "public/vendor/planwalk/planwalk.html", "utf8");
const at = (src: string, from: string, to: string) => { const i = src.indexOf(from); if (i < 0) return ""; return src.slice(i, src.indexOf(to, i)); };

const hrefSrc = at(html, "function trWalkHref(){", "\nfunction trWalkHtml");
const htmlSrc = at(html, "function trWalkHtml(){", "\n}\n") + "\n}";

function tour(o: { ver?: number; en?: boolean } = {}) {
  const stubs = {
    trEditable: () => true, TR_EN: () => !!o.en, trJobId: () => "J".repeat(22), trKey: () => "k".repeat(22), escHtml: (s: string) => String(s).replace(/&/g, "&amp;"),
    window: { __TOUR_VER: o.ver ?? 0 }, location: { origin: "https://remont-lab.online" },
    document: { createElement: () => ({ getContext: () => ({ getExtension: () => ({ UNMASKED_RENDERER_WEBGL: 1 }), getParameter: () => "NVIDIA GeForce" }) }) },
  };
  const names = Object.keys(stubs);
  return new Function(...names, `let TR_WGL=null;\n${at(html, "function trWalkGl(){", "\nfunction trWalkHref")}\n${hrefSrc}\n${htmlSrc}\nreturn {trWalkHtml, trWalkHref};`)(
    ...names.map((n) => (stubs as Record<string, unknown>)[n])) as { trWalkHtml: () => string; trWalkHref: () => string };
}

describe("«Пройтись в 3D»: адрес кнопки тура", () => {
  it("адрес бродилки содержит `issues=0` (после `plan=`, план закодирован целиком) — RU, EN и с версией тура", () => {
    for (const o of [{}, { en: true }, { ver: 4 }, { en: true, ver: 7 }]) {
      const href = tour(o).trWalkHref();
      expect(href.startsWith("/vendor/planwalk/planwalk.html?plan=")).toBe(true);
      const u = new URL(href, "https://remont-lab.online");
      expect(u.searchParams.get("issues")).toBe("0");
      expect(u.searchParams.get("plan")).toContain("/api/trial/"); // плановый адрес не потерян и не «съел» параметр
    }
  });
  it("кнопка в разметке ведёт по этому адресу (`&amp;issues=0` в href), ссылка открывается в новой вкладке", () => {
    const h = tour().trWalkHtml();
    expect(h).toMatch(/data-tr-walk="1" href="[^"]*&amp;issues=0"/);
    expect(h).toContain('target="_blank"');
  });
  it("обхода нет: ни `trWalkOpen`/`onclick` у кнопки, ни `TR_WALK_HIDE`, ни стиля `tr-nopanel` в странице тура", () => {
    for (const s of ["trWalkOpen", "TR_WALK_HIDE", "tr-nopanel"]) expect(html).not.toContain(s);
    expect(htmlSrc).not.toContain("onclick");
    expect(html).not.toMatch(/\.pw-issues/); // страница тура про классы просмотрщика не знает
  });
});

describe("planwalk.html: параметр `issues=0` прячет панель проверок и значок «⚠ N»", () => {
  const sigSrc = at(pw, "function $g({", "{let f=n(\"style\"");
  const ueSrc = at(pw, "let ue=()=>", ";function de()");
  const deSrc = at(pw, "function de(){", ",Y.hidden=");
  const callSrc = at(pw, "onLayout:()=>{Xe(),Oe(),Dt()}", ");k.registerMenuHead");

  it("просмотрщик читает параметр рядом с `framing`/`materials`: `URLSearchParams(location.search).get(\"issues\")===\"0\"`, и передаёт его в верхнюю полосу", () => {
    expect(callSrc).toContain('hideIssues:new URLSearchParams(location.search).get("issues")==="0"');
    expect(sigSrc).toMatch(/hideIssues=!1\}\)$/); // у полосы это необязательный параметр, по умолчанию «показывать»
  });
  it("значение параметра: только `issues=0` включает скрытие; нет параметра, `1`, пусто — панель как была", () => {
    const expr = callSrc.slice(callSrc.indexOf("hideIssues:") + "hideIssues:".length).replace(/\}$/, ""); // хвост — закрывающая скобка объекта параметров
    const read = (search: string) => new Function("location", `return ${expr}`)({ search }) as boolean;
    expect(read("?plan=X&issues=0")).toBe(true);
    expect(read("?issues=0&lang=en")).toBe(true);
    expect(read("?plan=X")).toBe(false);
    expect(read("")).toBe(false);
    expect(read("?plan=X&issues=1")).toBe(false);
    expect(read("?plan=X&issues=")).toBe(false);
  });
  it("панель (`ue`) и значок (`C.hidden`) при hideIssues не показываются ни при каком числе замечаний, раскладке и режиме; без него — как было", () => {
    expect(ueSrc).toContain("!hideIssues");
    expect(deSrc).toContain("C.hidden=E===0||hideIssues");
    expect(deSrc).toContain("o.hidden=!ue()");
    const ue = (E: number, S: boolean, T: string, hideIssues: boolean) => new Function("E", "S", "T", "hideIssues", `${ueSrc};return ue()`)(E, S, T, hideIssues) as boolean;
    const badge = (E: number, hideIssues: boolean) => new Function("E", "hideIssues", `const C={};${deSrc.slice(deSrc.indexOf("C.hidden="))};return C.hidden`)(E, hideIssues) as boolean;
    for (const E of [0, 1, 3, 40]) for (const S of [true, false]) for (const T of ["dollhouse", "top", "walk"]) expect(ue(E, S, T, true)).toBe(false);
    for (const E of [1, 3, 40]) expect(badge(E, true)).toBe(true);
    // контроль «как было»: без параметра панель раскрыта при замечаниях, значок виден
    expect(ue(3, true, "dollhouse", false)).toBe(true);
    expect(ue(0, true, "dollhouse", false)).toBe(false);
    expect(badge(3, false)).toBe(false);
    expect(badge(0, false)).toBe(true);
  });
  it("замечания просмотрщик считает как раньше (`E=O.issues`) — прячется только показ", () => {
    expect(pw).toContain("E=O.issues,y=O.errors||0");
    expect(pw).toContain('class:"pw-issues-btn"');
    expect(pw).toContain('class:"pw-issues",hidden');
  });
  it("правка точечная: других мест `hideIssues` в файле нет, страница владельца (lib/trial/owner-check.ts) параметр не добавляет", () => {
    expect(pw.split("hideIssues").length - 1).toBe(4); // сигнатура, `ue`, `C.hidden`, вызов
    const owner = readFileSync("lib/trial/owner-check.ts", "utf8");
    expect(owner).not.toContain("issues=0");
  });
});
