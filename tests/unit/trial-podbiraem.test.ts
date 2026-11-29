import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ТУР ПРОБЫ: ВКЛАДКИ «ИНТЕРЬЕР / ПЛАН КВАРТИРЫ» ДО МЕБЕЛИ И ЛИСТ НА ВЕСЬ ЭКРАН (T-try-podbiraem; владелец TG 2362, 2369).
// 1) Пока в данных тура нет ни одного варианта с мебелью — вкладки «Интерьер» нет в разметке (не спрятана), любой вход на неё ведёт на «План квартиры»;
//    есть мебель — вкладка на месте, открывается «Интерьер». /demo (не проба) — как было.
// 2) Путь Этажей до подтверждения планировки: на плане честная строка вместо крутилки «Подбираем мебель…».
// 3) Ссылки «Открыть файл» у 2D-планировки нет; нажатие на лист открывает его на весь экран (`trSrcZoom`).
// Тест гоняет настоящий код страницы (функции вырезаны из index.html) на заглушках. КОНТРОЛЬ «минус»: `PODBIRAEM_PAGE=<index.html из origin/main>` —
// первые тесты красные (в прежней странице этих функций нет). Живые кадры — `remlab-logs/common-manager/try-podbiraem/kadry`.
const html = readFileSync(process.env.PODBIRAEM_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const MISSING: string[] = [];   // нет в странице → тест «функции есть» красный, остальные падают по одному (а не весь файл разом)
const at = (from: string, to: string) => { const i = html.indexOf(from); if (i < 0) { MISSING.push(from); return ""; } return html.slice(i, html.indexOf(to, i)); };

const noInteriorSrc = at("const trNoInterior=", "\n");
const tabsVarSrc = at("let TR_TAB_ROOM=null;", "\n");
const tabsSrc = at("function trTabsSync(){", "\n}\n") + "\n}";
const noteSrc = at("function trPlanFurnNote(box){", "\n}\n") + "\n}";
const showTabSrc = at("function showTab(which){", "\n}\n") + "\n}";

type Btn = { dataset: { view: string }; onclick: unknown; classList: { toggle: () => void }; setAttribute: () => void; remove: () => void };
function world(o: { trial: boolean; items: boolean; flags?: string[]; confirmed?: boolean; en?: boolean }) {
  const kids: Btn[] = [];
  const mk = (view: string): Btn => { const b: Btn = { dataset: { view }, onclick: () => undefined, classList: { toggle() {} }, setAttribute() {}, remove() { const i = kids.indexOf(b); if (i >= 0) kids.splice(i, 1); } }; return b; };
  kids.push(mk("room"), mk("plan"));
  const hv = { hidden: false, kids, querySelector: (s: string) => kids.find((k) => k.dataset.view === /"(\w+)"/.exec(s)![1]) ?? null, querySelectorAll: () => kids,
    insertBefore: (n: Btn) => { kids.unshift(n); }, get firstChild() { return kids[0]; } };
  const els: Record<string, { hidden: boolean; children: unknown[] }> = { "screen-plan": { hidden: true, children: [] }, "screen-room": { hidden: false, children: [] },
    "screen-fav": { hidden: true, children: [] }, hmMix: { hidden: false, children: [] } };
  const calls: string[] = [];
  const stubs = {
    TRIAL: () => o.trial, D: { variants: [{ items: o.items ? [{}] : [] }, { items: [] }], trial: { flags: o.flags ?? [] } },
    document: { getElementById: (id: string) => (id === "hmView" ? hv : els[id] ?? { hidden: false, children: [] }), body: { classList: { toggle() {} } } },
    homeTips: () => {}, homeBotShow: () => {}, syncHash: (w: string) => calls.push("hash:" + w), flatPlan: () => calls.push("flatPlan"), draw: () => calls.push("draw"),
    drawHome: () => calls.push("drawHome"), fitMeta: () => {}, curScreen: () => "plan", pageScrollTo: () => {},
    TCF: { ed: o.confirmed ? { confirmedAt: "2026-11-29T18:00:00Z" } : null }, TR_EN: () => !!o.en,
    trNoFurnPath: () => (o.flags ?? []).includes("neural_plan_v1") && !o.items,
  };
  const names = Object.keys(stubs);
  const code = `${tabsVarSrc}\n${noInteriorSrc}\n${tabsSrc}\n${noteSrc}\n${showTabSrc}\nreturn {trNoInterior, trTabsSync, trPlanFurnNote, showTab};`;
  const api = new Function(...names, code)(...names.map((n) => (stubs as Record<string, unknown>)[n]));
  const box = { html: "", insertAdjacentHTML(_p: string, h: string) { this.html += h; } };
  return { api, kids, els, calls, box, hv };
}
const tabs = (w: ReturnType<typeof world>) => w.kids.map((k) => k.dataset.view);

const zoomSrcAll = at("function trSrcZoom(){", "\n}\nfunction trSrcPlan");

describe("тур пробы: вкладки до появления мебели", () => {
  it("правило есть в странице: trNoInterior, trTabsSync, trPlanFurnNote, trSrcZoom", () => {
    expect(MISSING).toEqual([]);
  });

  it("мебели нет → trNoInterior() истина; есть → ложь; /demo → ложь", () => {
    expect(world({ trial: true, items: false }).api.trNoInterior()).toBe(true);
    expect(world({ trial: true, items: true }).api.trNoInterior()).toBe(false);
    expect(world({ trial: false, items: false }).api.trNoInterior()).toBe(false);
  });

  it("мебели нет: вкладки «Интерьер» нет в разметке, остаётся «План квартиры»; переключатель скрыт (одна вкладка)", () => {
    const w = world({ trial: true, items: false, flags: ["neural_plan_v1"] });
    w.api.showTab("plan");
    expect(tabs(w)).toEqual(["plan"]);
    expect(w.hv.hidden).toBe(true);
  });

  it("мебели нет: любой вход на «Интерьер» (showTab('room'), #room, #v=) открывает «План квартиры», а не пустую витрину", () => {
    const w = world({ trial: true, items: false, flags: ["neural_plan_v1"] });
    w.api.showTab("room");
    expect(w.els["screen-plan"]!.hidden).toBe(false);
    expect(w.els["screen-room"]!.hidden).toBe(true);
    expect(w.calls).toContain("flatPlan");
    expect(w.calls).not.toContain("draw");
    expect(w.calls).toContain("hash:plan");
  });

  it("мебель есть: обе вкладки, «Интерьер» открывается как открывался", () => {
    const w = world({ trial: true, items: true, flags: ["neural_plan_v1"] });
    w.api.showTab("room");
    expect(tabs(w)).toEqual(["room", "plan"]);
    expect(w.hv.hidden).toBe(false);
    expect(w.els["screen-room"]!.hidden).toBe(false);
    expect(w.calls).toContain("draw");
  });

  it("убрана кодом, затем мебель появилась в тех же данных → кнопка возвращается первой и кликабельна", () => {
    const D = { variants: [] as { items: unknown[] }[] };
    const kids: { dataset: { view: string }; onclick: unknown; remove: () => void }[] = [];
    const mk = (view: string) => { const b = { dataset: { view }, onclick: null as unknown, remove() { kids.splice(kids.indexOf(b), 1); } }; return b; };
    kids.push(mk("room"), mk("plan"));
    const hv = { querySelector: (s: string) => kids.find((k) => k.dataset.view === /"(\w+)"/.exec(s)![1]) ?? null, insertBefore: (n: (typeof kids)[number]) => { kids.unshift(n); }, get firstChild() { return kids[0]; } };
    const stubs = { TRIAL: () => true, D, document: { getElementById: () => hv }, curScreen: () => "plan", showTab: () => {}, pageScrollTo: () => {} };
    const names = Object.keys(stubs);
    const api = new Function(...names, `${tabsVarSrc}\n${noInteriorSrc}\n${tabsSrc}\nreturn {trTabsSync};`)(...names.map((n) => (stubs as Record<string, unknown>)[n]));
    api.trTabsSync();
    expect(kids.map((k) => k.dataset.view)).toEqual(["plan"]);
    D.variants.push({ items: [{}] });   // мебель пришла
    api.trTabsSync();
    expect(kids.map((k) => k.dataset.view)).toEqual(["room", "plan"]);
    expect(typeof kids[0]!.onclick).toBe("function");
  });

  it("/demo (не проба): вкладки не трогаются — обе на месте, «Интерьер» открывается", () => {
    const w = world({ trial: false, items: false });
    w.api.showTab("room");
    expect(tabs(w)).toEqual(["room", "plan"]);
    expect(w.els["screen-room"]!.hidden).toBe(false);
    expect(w.calls).toContain("draw");
  });
});

describe("тур пробы: строка про мебель на плане (путь Этажей, планировка не подтверждена)", () => {
  it("RU и EN, без крутилки, без слова «Подбираем»", () => {
    for (const en of [false, true]) {
      const w = world({ trial: true, items: false, flags: ["neural_plan_v1"], en });
      w.api.trPlanFurnNote(w.box);
      expect(w.box.html).toContain("data-tr-nofurn");
      expect(w.box.html).toMatch(en ? /We’ll place the furniture after you confirm the layout/ : /Мебель расставим после подтверждения планировки/);
      expect(w.box.html).not.toMatch(/Подбираем|Choosing|tr-spin/);
    }
  });
  it("планировка подтверждена, мебель есть или это не проба — строки нет", () => {
    for (const o of [{ trial: true, items: false, flags: ["neural_plan_v1"], confirmed: true }, { trial: true, items: true, flags: ["neural_plan_v1"] }, { trial: false, items: false, flags: ["neural_plan_v1"] }]) {
      const w = world(o);
      w.api.trPlanFurnNote(w.box);
      expect(w.box.html).toBe("");
    }
  });
});

describe("лист 2D-планировки: без ссылки «Открыть файл», нажатие — на весь экран", () => {
  const zoomSrc = zoomSrcAll;
  it("в странице нет надписи «Открыть файл / Open file» и ссылки на исходник", () => {
    expect(html).not.toMatch(/Открыть файл|Open file/);
    expect(html).not.toMatch(/trSrcUrl\(true\)/);
  });
  it("лист кликабелен (курсор, фокус, Enter) и зовёт trSrcZoom", () => {
    const planSrc = at("function trSrcPlan(box,svg,edit){", "\n}\n");
    expect(planSrc).toContain("src.onclick=trSrcZoom");
    expect(planSrc).toContain("zoom-in");
  });
  it("окно на весь экран: fixed inset 0, диалог; закрытие — крестик, фон, Esc", () => {
    expect(zoomSrc).toMatch(/position:fixed;inset:0/);
    expect(zoomSrc).toContain("setAttribute('role','dialog')");
    expect(zoomSrc).toContain("data-z=\"x\"");
    expect(zoomSrc).toMatch(/e\.key==='Escape'/);
    expect(zoomSrc).toMatch(/e\.target===bk\|\|e\.target===sc/);
    expect(zoomSrc).toContain("wheel");   // колесо с Ctrl
    expect(zoomSrc).toContain("pointermove");   // щипок на телефоне
  });
});
