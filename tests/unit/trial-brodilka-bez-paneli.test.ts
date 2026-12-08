import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// БРОДИЛКА 3D ТУРА /try («Пройтись в 3D») БЕЗ ПАНЕЛИ ПРОВЕРОК — параметр адреса `?issues=0` (T-try-brodilka-issues-0; директор 29.11, ADR-0299: служебное прячем).
// Planwalk показывает «Issues: 0 errors, N warnings» (английский технический текст W102…) раскрытой панелью на ПК и значком «⚠ N» на телефоне.
// Способ ОДИН: кнопка тура добавляет к адресу `&issues=0`, просмотрщик сам не показывает панель и значок при любом способе открытия
// (обычный клик, Ctrl/Shift, «в новой вкладке», долгое нажатие, прямой переход по адресу). Прежний обход (стиль через window.open) удалён.
// Без параметра (страница владельца /check?o=, прямой planwalk.html на /demo) — панель как была.
// Браузера в тесте нет: страницу тура режем по тексту и гоняем её функции на заглушках; файл просмотрщика проверяем по тексту (минифицирован) —
// из него вырезаются сами правила показа (`ue`, `R.hidden`) и чтение параметра, и считаются на заданных значениях.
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
  it("язык тура уходит в бродилку: `lang=ru|en` по языку тура, `issues=0` остаётся последним (T-try-brodilka-chistyj-vid)", () => {
    for (const [o, lang] of [[{}, "ru"], [{ en: true }, "en"], [{ ver: 4 }, "ru"], [{ en: true, ver: 7 }, "en"]] as const) {
      const href = tour(o).trWalkHref();
      const u = new URL(href, "https://remont-lab.online");
      expect(u.searchParams.get("lang")).toBe(lang);              // у САМОЙ бродилки (а не внутри `plan=`)
      expect(u.searchParams.get("issues")).toBe("0");
      expect(href.endsWith("&issues=0")).toBe(true);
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
  const sigSrc = at(pw, "function Kg({", "{let f=n(\"style\"");
  const ueSrc = at(pw, "let ue=()=>", ";function de()");
  const deSrc = at(pw, "function de(){", ",Y.hidden=");
  const callSrc = at(pw, "onLayout:()=>{Xe(),Oe(),Ut()}", "});");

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
  it("панель (`ue`) и значок (`R.hidden`) при hideIssues не показываются ни при каком числе замечаний, раскладке и режиме; без него — как было", () => {
    expect(ueSrc).toContain("!hideIssues");
    expect(deSrc).toContain("R.hidden=E===0||hideIssues");
    expect(deSrc).toContain("o.hidden=!ue()");
    const ue = (E: number, S: boolean, T: string, hideIssues: boolean) => new Function("E", "S", "T", "hideIssues", `${ueSrc};return ue()`)(E, S, T, hideIssues) as boolean;
    const badge = (E: number, hideIssues: boolean) => new Function("E", "hideIssues", `const R={};${deSrc.slice(deSrc.indexOf("R.hidden="))};return R.hidden`)(E, hideIssues) as boolean;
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
    expect(pw.split("hideIssues").length - 1).toBe(4); // сигнатура, `ue`, `R.hidden`, вызов
    const owner = readFileSync("lib/trial/owner-check.ts", "utf8");
    expect(owner).not.toContain("issues=0");
  });
});

// «ЧИСТЫЙ ВИД» БРОДИЛКИ (T-try-brodilka-chistyj-vid): тот же `issues=0` прячет служебные кнопки (Examples, Paste JSON, Export GLB/PNG, Standalone HTML, Copy link,
// Copy long link, Share image, Report a bad reading, About, Help; в «Menu» телефона ещё «Open file» и PL/EN), «Scale estimated» — по языку тура.
// Кнопки просто НЕ создаются в полосе (меню телефона собирается из детей полосы); управление видом (режимы, Explode, Cutaway/Labels/Textures) остаётся.
describe("planwalk.html: `issues=0` — чистый вид для покупателя", () => {
  const toolsSrc = (() => {
    const i = pw.indexOf("...(hideTools?[]:["); if (i < 0) return "";
    const end = "at.help)])"; const j = pw.indexOf(end, i); return j < 0 ? "" : pw.slice(i, j + end.length);
  })();
  const stub = new Proxy({}, { get: (_t, k) => String(k) });
  const bar = (hideTools: boolean) => new Function("hideTools", "d", "Ge", "ti", "T", "H", "Qc", "O", "$e", "p", "v", "f", "x", "at",
    `return [${toolsSrc}].flat()`)(hideTools, "EXAMPLES", (_t: string, _a: unknown, ...c: unknown[]) => c.flat().join(""), () => 0, 0, {}, () => 0, () => "", () => "",
    { controls: ["COPY", "COPYLONG", "SHARE"] }, { toolbarButton: "REPORT" }, { button: "ABOUT" }, { open: () => 0 }, stub) as string[];

  it("флаг один и тот же, что у панели: `hideTools=…get(\"issues\")===\"0\"` — создаётся в начале окна", () => {
    expect(pw).toContain('let hideTools=new URLSearchParams(location.search).get("issues")==="0",r=Object.fromEntries(');
    expect(pw.split("hideTools").length - 1).toBe(5); // флаг, полоса, вызов Dg, «Open file», PL/EN (держим точечность)
  });
  it("полоса: при `issues=0` служебные кнопки не создаются совсем; без него — все на месте, в прежнем порядке", () => {
    expect(toolsSrc).not.toBe("");
    expect(bar(true)).toEqual([]);
    expect(bar(false)).toEqual(["EXAMPLES", "paste", "exportGlb", "exportPng", "standalone", "COPY", "COPYLONG", "SHARE", "REPORT", "ABOUT", "help"]);
  });
  it("управление видом (режимы, Explode, Cutaway, Labels, Textures) — вне условия, остаётся при `issues=0`", () => {
    const barAll = at(pw, 'b=Ge("div",{class:"pw-bar"},', ",_=Ge(\"div\",{class:\"pw-card\"}");
    const cond = barAll.indexOf("...(hideTools?[]:[");
    for (const keep of ['Jc.map(I=>r[I])', "at.explode", "at.cutaway", "at.labels", "at.textures", 'class:"pw-spacer"']) {
      const k = barAll.indexOf(keep); expect(k).toBeGreaterThan(-1); expect(k).toBeLessThan(cond);
    }
    for (const gone of ["at.paste", "at.exportGlb", "at.exportPng", "at.standalone", "p.controls", "v.toolbarButton", "f.button", "at.help"]) {
      expect(barAll.indexOf(gone)).toBeGreaterThan(cond);
    }
  });
  it("меню телефона: «Open file» не передаётся, PL/EN в шапке меню не регистрируется — только при `issues=0`", () => {
    expect(pw).toContain("openFile:hideTools?void 0:()=>N.click(),onLayout");
    expect(pw).toContain("hideTools||k.registerMenuHead(Yc({h:Ge,onPick:I=>Ps(I)}).el),");
  });
  it("«Scale estimated»: по языку тура — `lang=ru` русский, `en` штатный; без `issues=0` как было", () => {
    const callSrc = at(pw, "hideTools?{ru:", ":null)");
    expect(callSrc).not.toBe("");
    const arg = (search: string, hideTools: boolean) => new Function("location", "hideTools", `return ${callSrc}:null`)({ search }, hideTools) as { ru: string; ruTip: string } | null;
    expect(arg("?lang=ru&issues=0", true)).toEqual({ ru: "Масштаб приблизительный", ruTip: "В заметке к плану масштаб указан приблизительно." });
    expect(arg("?lang=en&issues=0", true)).toEqual({ ru: "", ruTip: "" });
    expect(arg("?issues=0", true)).toEqual({ ru: "", ruTip: "" });
    expect(arg("?lang=ru", false)).toBeNull();
  });
  it("значок масштаба: текст по `clean`, пустой — штатный; нажатие при `clean` не открывает «About»", () => {
    const agSrc = at(pw, "function Dg(n,e,clean){", "var Wc=");
    expect(agSrc).not.toBe("");
    const run = (clean: { ru: string; ruTip: string } | null) => {
      let eCalls = 0;
      const n = (_t: string, a: Record<string, unknown> = {}) => ({ a, textContent: "", title: "", hidden: false, disabled: false, hasAttribute: () => false, scrollTop: 0, onclick: a.onclick as undefined | (() => void) });
      const Dg = new Function("Bt", "Lg", "Ng", "o1", "ti", `${agSrc}\nreturn Dg;`)((k: string) => `EN:${k}`, () => false, () => ({}), () => [], () => 0) as
        (n: unknown, e: () => unknown, c: unknown) => { badge: { textContent: string; title: string; onclick?: () => void } };
      const r = Dg(n, () => { eCalls++; return { model: false }; }, clean);
      r.badge.onclick?.();
      return { text: r.badge.textContent, tip: r.badge.title, eCalls };
    };
    expect(run(null)).toEqual({ text: "EN:scaleBadge", tip: "EN:scaleBadgeTip", eCalls: 1 });                      // как было: нажатие → About
    expect(run({ ru: "Масштаб приблизительный", ruTip: "подсказка" })).toEqual({ text: "Масштаб приблизительный", tip: "подсказка", eCalls: 0 });
    expect(run({ ru: "", ruTip: "" })).toEqual({ text: "EN:scaleBadge", tip: "EN:scaleBadgeTip", eCalls: 0 });       // en-тур: штатный текст, About не открывается
  });
});
