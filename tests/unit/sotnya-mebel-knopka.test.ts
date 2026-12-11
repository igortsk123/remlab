import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import TUR_EKRAN from "@/tools/scout/rules/tur-ekran.json";

// КНОПКИ «С мебелью | Без мебели» НА ПЛАНЕ СОТНИ (T-20261211-mebel-knopka, владелец TG 5188): мебель на векторном плане прячется классом,
// а не пересборкой; стены, двери, окна, названия и площади остаются. Выбор — в адресе (`?mebel=0`), поэтому держится при листании.
// Правило общее на все листы, без ID; выключатель — `tools/scout/rules/tur-ekran.json#mebel_knopka`. Функции достаём из страницы как есть.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const pager = html.slice(html.indexOf("ЛИСТАЛКА СОТНИ BEGIN"));
const part = (from: string, to: string): string => {
  const i = pager.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return pager.slice(i, pager.indexOf(to, i));
};
const pureSrc = part("function pgFurnOn(", "function pgPlanImg(");
const pure = new Function(`${pureSrc}\nreturn {pgFurnOn, pgFurnSearch};`)() as { pgFurnOn(s: string): boolean; pgFurnSearch(s: string, on: boolean): string };

describe("выбор вида — в адресе", () => {
  it("по умолчанию «С мебелью»; в адресе только «без мебели»; прочие параметры остаются", () => {
    expect(pure.pgFurnOn("")).toBe(true);
    expect(pure.pgFurnOn("?p=e001-aa&lang=ru")).toBe(true);
    expect(pure.pgFurnOn("?p=e001-aa&mebel=0")).toBe(false);
    expect(pure.pgFurnSearch("?p=e001-aa&lang=en", false)).toBe("?p=e001-aa&lang=en&mebel=0");
    expect(pure.pgFurnSearch("?p=e001-aa&lang=en&mebel=0", true)).toBe("?p=e001-aa&lang=en");
    expect(pure.pgFurnSearch("?mebel=0", true)).toBe("");
  });
  it("листалка и «Все листы» переносят адрес целиком — выбор переживает листание", () => {
    const u = new Function(`${part("function pgUrl(", "function pgPlanImg(")}\nreturn {pgUrl, pgGridUrl};`)() as never as {
      pgUrl(s: string, h: string, id: string): string; pgGridUrl(s: string, h: string, on: boolean): string;
    };
    expect(u.pgUrl("?p=e001-aa&mebel=0&lang=ru", "#plan", "e002-bb")).toBe("?p=e002-bb&mebel=0&lang=ru#plan");
    expect(u.pgGridUrl("?p=e001-aa&mebel=0", "", true)).toBe("?p=e001-aa&mebel=0&vse=1");
  });
});

// Страница на заглушках: настоящие `furOn / furHas / furApply / furSet / furBar / furInit` из страницы.
type Cls = Set<string>;
type Node = {
  id?: string; className: string; hidden?: boolean; kids: Node[]; attrs: Record<string, string>; cls: Cls; textContent?: string; click?: () => void;
  classList: { toggle(n: string, f: boolean): void; contains(n: string): boolean; add(n: string): void }; children: Node[];
  setAttribute(k: string, v: string): void; getAttribute(k: string): string | null; appendChild(n: Node): Node; addEventListener(t: string, f: () => void): void;
};
const mk = (): Node => {
  const cls: Cls = new Set();
  const n: Node = {
    className: "", kids: [], attrs: {}, cls, children: [],
    classList: { toggle: (c, f) => { if (f) cls.add(c); else cls.delete(c); }, contains: (c) => cls.has(c), add: (c) => cls.add(c) },
    setAttribute(k, v) { n.attrs[k] = v; }, getAttribute: (k) => n.attrs[k] ?? null,
    appendChild(c) { n.kids.push(c); n.children.push(c); return c; },
    addEventListener(t, f) { if (t === "click") n.click = f; },
  };
  return n;
};
const make = (opts: { search?: string; furniture?: boolean; ru?: Record<string, unknown>; cap?: boolean; embed?: boolean }) => {
  const loc = { search: opts.search ?? "?p=e001-aa", pathname: "/t/", hash: "#plan" };
  const flat = mk(), cap = mk(), zoom = mk();
  flat.id = "flatRooms";
  (zoom as Node & { querySelector(s: string): Node | null }).querySelector = (s: string) => (s === ".pgZF" ? zoom.kids.find((k) => k.className.includes("pgZF")) ?? null : null);
  (cap as Node & { querySelector(s: string): Node | null }).querySelector = (s: string) => (s === ".pg-fur" ? cap.kids.find((k) => k.className.startsWith("pg-fur")) ?? null : null);
  const doc = {
    createElement: () => { const e = mk(); return e; },
    querySelector: (s: string) => (s === "#flatRooms svg [data-tr-furn] [data-furn]" ? (opts.furniture ? {} : null) : s === ".pg-our .pg-cap" ? (opts.cap === false ? null : cap) : null),
    querySelectorAll: (s: string) => (s === ".pg-fur" ? [...cap.kids, ...zoom.kids].filter((k) => k.className.startsWith("pg-fur")) : []),
  };
  const hist = { state: null as unknown, replaceState: (_s: unknown, _t: string, url: string) => { const q = url.indexOf("?"), h = url.indexOf("#"); loc.search = q < 0 ? "" : url.slice(q, h < 0 ? undefined : h); } };
  const MO: { new (f: () => void): { observe(): void } } = class { constructor(public f: () => void) {} observe() { observers.push(this.f); } };
  const observers: (() => void)[] = [];
  const src = part("function furOn(", "// PURE BEGIN");
  const api = new Function("MutationObserver", "pgFurnOn", "pgFurnSearch", "location", "history", "document", "window", "$", "RU", "T",
    `${src}\nreturn {furOn, furHas, furApply, furSet, furBar, furInit};`)(
    MO, pure.pgFurnOn, pure.pgFurnSearch, loc, hist, doc, { MutationObserver: MO, ...(opts.embed ? { __EMBED: 1 } : {}) }, (id: string) => (id === "flatRooms" ? flat : id === "pgZoom" ? zoom : null),
    { mebel_knopka: true, ...(opts.ru ?? {}) }, (ru: string) => ru) as Record<string, (...a: never[]) => unknown> & { furBar(x: string): Node; furInit(): void; furSet(on: boolean): void; furApply(): void };
  return { api, loc, flat, cap, zoom, observers };
};

describe("кнопки на плане: включено", () => {
  it("две кнопки в строке над планом; «С мебелью» нажата по умолчанию, класса нет", () => {
    const p = make({ furniture: true });
    p.api.furInit();
    const bar = p.cap.kids.find((k) => k.className === "pg-fur")!;
    expect(bar).toBeTruthy();
    expect(bar.hidden).toBe(false);
    expect(bar.kids.map((b) => b.textContent)).toEqual(["С мебелью", "Без мебели"]);
    expect(bar.kids.map((b) => b.getAttribute("data-fur"))).toEqual(["1", "0"]);
    expect(bar.kids.map((b) => b.getAttribute("aria-pressed"))).toEqual(["true", "false"]);
    expect(p.flat.cls.has("pg-nofur")).toBe(false);
    expect(p.observers).toHaveLength(1);                            // план перерисовали — класс и кнопки пересчитываются
  });
  it("«Без мебели» — класс на плане и выбор в адресе; «С мебелью» — обратно, адрес чистый", () => {
    const p = make({ furniture: true });
    p.api.furInit();
    const bar = p.cap.kids[0]!;
    bar.kids[1]!.click!();
    expect(p.flat.cls.has("pg-nofur")).toBe(true);
    expect(p.loc.search).toBe("?p=e001-aa&mebel=0");
    expect(bar.kids.map((b) => b.getAttribute("aria-pressed"))).toEqual(["false", "true"]);
    bar.kids[0]!.click!();
    expect(p.flat.cls.has("pg-nofur")).toBe(false);
    expect(p.loc.search).toBe("?p=e001-aa");
  });
  it("лист открыт с выбором «без мебели» (после листания) — мебели нет сразу, нажата вторая кнопка", () => {
    const p = make({ furniture: true, search: "?p=e002-bb&mebel=0&lang=en" });
    p.api.furInit();
    expect(p.flat.cls.has("pg-nofur")).toBe(true);
    expect(p.cap.kids[0]!.kids.map((b) => b.getAttribute("aria-pressed"))).toEqual(["false", "true"]);
  });
  it("полный экран: окно плана получает тот же класс, кнопки — те же", () => {
    const p = make({ furniture: true, search: "?p=e001-aa&mebel=0" });
    p.zoom.kids.push(p.api.furBar("pgZF"));
    p.api.furApply();
    expect(p.zoom.cls.has("pg-nofur")).toBe(true);
    expect(p.zoom.kids[0]!.className).toBe("pg-fur pgZF");
    expect(p.zoom.kids[0]!.hidden).toBe(false);
    expect(p.zoom.cls.has("pgZP")).toBe(true);                       // план вписан над кнопками
    expect(pager).toContain("#pgZoom.pgZP>svg{height:calc(100% - 76px");
  });
  it("полный экран листа без мебели: места под кнопки не занимаем", () => {
    const p = make({ furniture: false });
    p.zoom.kids.push(p.api.furBar("pgZF"));
    p.api.furApply();
    expect(p.zoom.cls.has("pgZP")).toBe(false);
  });
});

describe("кнопки на плане: нет там, где не нужны", () => {
  it("лист без мебели в данных — кнопки скрыты и класса нет (даже если в адресе «без мебели»)", () => {
    const p = make({ furniture: false, search: "?p=e003-cc&mebel=0" });
    p.api.furInit();
    expect(p.cap.kids[0]!.hidden).toBe(true);
    expect(p.flat.cls.has("pg-nofur")).toBe(false);
  });
  it("выключатель mebel_knopka=false — кнопок нет вовсе, мебель всегда на плане", () => {
    const p = make({ furniture: true, ru: { mebel_knopka: false }, search: "?p=e001-aa&mebel=0" });
    p.api.furInit();
    expect(p.cap.kids).toHaveLength(0);
    expect(p.flat.cls.has("pg-nofur")).toBe(false);
  });
  it("выключатель снят, в адресе «без мебели», открыт полный экран плана — мебель видна везде (приёмка 65)", () => {
    const p = make({ furniture: true, ru: { mebel_knopka: false }, search: "?p=e001-aa&mebel=0" });
    p.flat.classList.add("pg-nofur");                                // даже если класс уже стоял — снимается
    p.zoom.classList.add("pg-nofur");
    p.api.furApply();                                                // его зовёт открытие полного экрана
    expect(p.flat.cls.has("pg-nofur")).toBe(false);
    expect(p.zoom.cls.has("pg-nofur")).toBe(false);
    expect(p.zoom.cls.has("pgZP")).toBe(false);
  });
  it("встройка (window.__EMBED) — кнопок нет и план не слушаем, даже при включённом выключателе", () => {
    const p = make({ furniture: true, search: "?p=e001-aa&mebel=0", embed: true });
    p.api.furInit();
    expect(p.cap.kids).toHaveLength(0);
    expect(p.observers).toHaveLength(0);
    expect(p.flat.cls.has("pg-nofur")).toBe(false);
  });
  it("нет строки над планом (/demo, встройка: листалка не стартует без sheets.json и ?p=) — ничего не делаем", () => {
    const p = make({ furniture: true, cap: false });
    p.api.furInit();
    expect(p.observers).toHaveLength(0);
    expect(p.flat.cls.has("pg-nofur")).toBe(false);
    expect(pager).toContain("if(RU.pager&&PL){ fetch('sheets.json'");   // без листа в адресе листалка (а с ней и кнопки) не запускается
    expect(pager).toContain("mount(); furInit(); warm();");             // кнопки ставятся только из листалки
    expect(html.slice(0, html.indexOf("ЛИСТАЛКА СОТНИ BEGIN"))).not.toContain("furInit");
  });
  it("выключатель — в правилах, включён, с объяснением; страница получает его как window.__TOUR_EKRAN", () => {
    const r = TUR_EKRAN as Record<string, unknown>;
    expect(r.mebel_knopka).toBe(true);
    expect(String(r._mebel_knopka_why).length).toBeGreaterThan(30);
    expect(pager).toContain("mebel_knopka:true},window.__TOUR_EKRAN");
  });
});

describe("прячется весь слой мебели, остальное остаётся", () => {
  it("CSS прячет слой мебели (с сантехникой и кухней — это один слой), подсказку предмета и легенду; стены, двери, окна, подписи не трогает", () => {
    const rule = pager.match(/#flatRooms\.pg-nofur \[data-tr-furn\][^{]*\{display:none\}/)![0];
    expect(rule).toContain("#flatRooms.pg-nofur [data-tr-furn-tip]");
    expect(rule).toContain("#flatRooms.pg-nofur [data-tr-furn-legend]");
    expect(rule).toContain("#pgZoom.pg-nofur [data-tr-furn]");
    expect(rule).not.toMatch(/text|data-labels|polygon|line|\[data-win\]|\[role/);
    // мебель, сантехника и кухня рисуются одним слоем `data-tr-furn` (trFurnLayer), подписи комнат — другим (`data-labels`)
    expect(html).toContain("function trFurnLayer(svg,items){ return trIconLayer(svg.appendChild(el('g',{'data-tr-furn':'1'})),items); }");
    expect(html).toContain("ABOVE.setAttribute('data-labels','1')");
    for (const t of ["ванна", "унитаз", "раковина", "кухня-ряд", "холодильник"]) expect(html, t).toContain(t);
  });
  it("палец попадает: кнопки не ниже 44 px; на телефоне — во всю ширину, подпись в одну строку", () => {
    expect(pager).toMatch(/\.pg-fur button\{white-space:nowrap;min-height:44px;/);
    expect(pager).toContain(".pg-fur button{flex:1}");
  });
});
