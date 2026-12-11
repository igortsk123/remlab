import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
// @ts-expect-error — .mjs без типов
import { absoluteImagePaths, sheetsIndex } from "@/tools/flat3d/sotnya-sheets.mjs";

// Н1 (T-20261209-a4-noch, владелец TG 3910/4244/4417): листалка листов сотни на странице тура + исходный лист рядом с НАШИМ планом, план — вектор (SVG страницы),
// на весь экран с масштабом и перетаскиванием. Правила общие, без ID листов; выключатели — `tools/scout/rules/tur-ekran.json` (`pager`, `sheet_beside`, `plan_zoom`).
// Чистые функции достаём из блока «ЛИСТАЛКА СОТНИ» страницы как есть.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const i = html.indexOf("// PURE BEGIN"), j = html.indexOf("// PURE END");
const L = (i > 0 && j > i ? new Function(`${html.slice(i, j)}\nreturn {pgNeighbour, pgUrl, pgSwipe, pgFit, pgZoom, pgPan, pgLens};`)() : {}) as Record<string, any>;
const list = [{ id: "e001-aa" }, { id: "e002-bb" }, { id: "e003-cc" }];

describe("листалка: соседние листы и адрес", () => {
  it("следующий/прежний; у края и у неизвестного листа — null", () => {
    expect(L.pgNeighbour(list, "e002-bb", 1).id).toBe("e003-cc");
    expect(L.pgNeighbour(list, "e002-bb", -1).id).toBe("e001-aa");
    expect(L.pgNeighbour(list, "e001-aa", -1)).toBeNull();
    expect(L.pgNeighbour(list, "e003-cc", 1)).toBeNull();
    expect(L.pgNeighbour(list, "нет", 1)).toBeNull();
  });
  it("номер листа — в адресе (?p=), остальные параметры и вкладка (#plan) остаются", () => {
    expect(L.pgUrl("?p=e001-aa&quiz=0&lang=ru", "#plan", "e002-bb")).toBe("?p=e002-bb&quiz=0&lang=ru#plan");
    expect(L.pgUrl("", "", "e001-aa")).toBe("?p=e001-aa");
  });
  it("свайп: влево — следующий, вправо — прежний; короткий, вертикальный и медленный — нет", () => {
    expect(L.pgSwipe(-120, 10, 300)).toBe(1);
    expect(L.pgSwipe(120, -10, 300)).toBe(-1);
    expect(L.pgSwipe(-40, 0, 200)).toBe(0);
    expect(L.pgSwipe(-120, 100, 300)).toBe(0);
    expect(L.pgSwipe(-120, 0, 900)).toBe(0);
  });
});

describe("план на весь экран: масштаб и перетаскивание по viewBox (вектор остаётся чётким)", () => {
  const base = [0, 0, 10, 5];
  it("приближение вокруг точки оставляет эту точку на месте и держит пределы 1×…14×", () => {
    const cw = 1000, ch = 500;                                   // вписано без полей: 100 px на единицу
    const z = L.pgZoom(base, base, 2, 250, 100, cw, ch);          // точка (2.5; 1)
    expect(z[2]).toBeCloseTo(5, 6);
    expect(z[0]).toBeCloseTo(1.25, 6);                           // 2.5 − 250/200: точка (2.5; 1) под курсором и после
    expect(z[1]).toBeCloseTo(0.5, 6);
    const far = L.pgZoom(base, base, 1000, 500, 250, cw, ch);
    expect(base[2]! / far[2]).toBeCloseTo(14, 6);
    expect(L.pgZoom(base, base, 0.1, 500, 250, cw, ch)).toEqual(base);   // дальше «весь лист» не уходим
  });
  it("лупа: точка под курсором — в центре круга, крупнее в k раз; мимо рисунка лупы нет", () => {
    // окно 1000×600, рисунок 10×5 → 100 px на единицу, поля сверху и снизу по 50 px
    const c = L.pgLens([0, 0, 10, 5], [0, 0, 10, 5], 250, 150, 1000, 600, 200, 2.5);
    expect(c[0] + c[2] / 2).toBeCloseTo(2.5, 6);
    expect(c[1] + c[3] / 2).toBeCloseTo(1, 6);
    expect(200 / c[2]).toBeCloseTo(250, 6);
    expect(L.pgLens([0, 0, 10, 5], [0, 0, 10, 5], 500, 20, 1000, 600, 200, 2.5)).toBeNull();
    // уже приближено вдвое: центр окна — центр кадра
    const z = L.pgLens([2, 1, 5, 2.5], [0, 0, 10, 5], 500, 300, 1000, 600, 200, 2.5);
    expect(z[0] + z[2] / 2).toBeCloseTo(4.5, 6);
    expect(200 / z[2]).toBeCloseTo(500, 6);
  });
  it("перетаскивание сдвигает кадр на dx/масштаб", () => {
    const p = L.pgPan([0, 0, 10, 5], 100, 0, 1000, 500);
    expect(p[0]).toBeCloseTo(-1, 6);
    expect(p[2]).toBe(10);
  });
});

describe("список листов для листалки (sheets.json)", () => {
  it("по порядку имён, исходный лист — только где картинка есть, адрес от страницы", () => {
    const r = sheetsIndex(["e002-bb", "e001-aa", "e001-aa", "x y"], (id: string) => id === "e001-aa");
    expect(r.sheets).toEqual([{ id: "e001-aa", list: "../img/e001-aa-list.jpg" }, { id: "e002-bb" }]);
    expect(r.index).toBe("../");
  });
  it("страница: блок под выключателями, без списка листов — не появляется", () => {
    expect(html).toContain("if(RU.pager&&PL){ fetch('sheets.json'");
    expect(html).toContain("if(!RU.sheet_beside||!cur.list)two.classList.add('nosrc');");
    expect(html).toContain("if(!RU.plan_zoom||$('pgZoom'))return;");
    expect(html).toContain("if(!j||!Array.isArray(j.sheets)||!PL)return;");
  });
});

// настоящие функции блока на заглушках узлов: что и куда страница кладёт
type El = { tag: string; id?: string; textContent: string; className: string; kids: El[]; children: El[]; attrs: Record<string, string>; appendChild(x: El): El; setAttribute(k: string, v: string): void; addEventListener(): void; classList: { add(): void } };
const el = (tag: string): El => {
  const kids: El[] = [];
  const o: El = { tag, textContent: "", className: "", kids, children: kids, attrs: {}, appendChild: (x) => { kids.push(x); return x; }, setAttribute: (k, v) => { o.attrs[k] = v; }, addEventListener: () => {}, classList: { add: () => {} } };
  return o;
};
const pager = html.slice(html.indexOf("ЛИСТАЛКА СОТНИ BEGIN"));
const part = (from: string, to: string) => pager.slice(pager.indexOf(from), pager.indexOf(to, pager.indexOf(from)));
const texts = (e: El): string[] => [...(e.textContent && !e.kids.length ? [e.textContent] : []), ...e.kids.flatMap(texts)];

describe("страница плана: подписи и место листалки (TG 4575/4576/4578)", () => {
  it("«Исходный лист», потом «Планировка» — и в переключателе телефона, и над колонками", () => {
    const panel = el("div"), rooms = el("div");
    const doc = { createElement: el, baseURI: "https://h/t/", querySelector: () => panel };
    new Function("document", "$", "T", "RU", "cur", "zoomOpen", `${part("function mount(){", "function warm(){")}\nmount();`)(
      doc, (id: string) => (id === "flatRooms" ? rooms : null), (ru: string) => ru, { plan_zoom: false, sheet_beside: true }, { list: "a.jpg" }, () => {});
    const [seg, left, right] = panel.kids[0]!.kids as [El, El, El];
    expect(seg.kids.map((b) => b.textContent)).toEqual(["Исходный лист", "Планировка"]);
    expect([texts(left)[0], texts(right)[0]]).toEqual(["Исходный лист", "Планировка"]);
    expect(html).not.toContain("Наш план");
  });
  it("заголовка карточки нет ни на телефоне, ни на ПК: слово уже на кнопке и над правой колонкой; без листалки и без кнопок — остаётся", () => {
    expect(pager).toContain("\n#screen-plan .panel:has(#pgTwo:not(.nosrc)) #flatTitle{display:none}\n");
    expect(pager).toContain("@media(min-width:701px){#screen-plan .panel:has(#pgTwo) #flatTitle{display:none}}");
    expect(html.match(/#flatTitle\{display:none\}/g)).toHaveLength(2);
  });
  it("листалка — последней в странице, а не над ней", () => {
    const wrap = el("div"), body = el("body"), first = el("section");
    wrap.appendChild(first);
    const doc = { createElement: el, body, querySelector: (s: string) => (s === ".wrap" ? wrap : null) };
    new Function("document", "$", "T", "S", "cur", "PL", "pgNeighbour", "go", `${part("function bar(){", "function keys(){")}\nbar();`)(
      doc, () => null, (ru: string) => ru, { sheets: list, index: "../" }, list[0], "e001-aa", L.pgNeighbour, () => {});
    expect(wrap.kids.map((x) => x.id ?? x.tag)).toEqual(["section", "pgBar"]);
    expect(body.kids).toHaveLength(0);
    expect(texts(wrap.kids[1]!)).toEqual(["‹", "Лист 1 из 3", "e001-aa", "›", "Все листы"]);
  });
});

describe("пути картинок тура — относительно страницы, без имени папки выкладки", () => {
  it("«/test/…/dimg/…» находится на любой глубине; img/, ../dimg/, https и ссылки магазина — нет", () => {
    const tour = { variants: [{ items: [{ sku: { img: "/test/etazhi-sotnya-v8/dimg/a1.jpg", url: "https://shop.ru/x" } }, { sku: { img: "img/b2.jpg" } }], decor: [{ sku: { img: "../dimg/c3.jpg", swatch: "/x/y.png" } }] }], cover: "https://cdn.ru/p.webp?v=2", proto: "//cdn.ru/p.png" };
    expect(absoluteImagePaths(tour)).toEqual(["/test/etazhi-sotnya-v8/dimg/a1.jpg", "/x/y.png"]);
  });
  it("тур с относительными путями — пусто", () => {
    expect(absoluteImagePaths({ a: ["img/a.jpg", "../dimg/b.JPG", { c: "https://h/i.png" }], d: "/api/route" })).toEqual([]);
  });
});

describe("«Все листы» — сетка плиток (директор 10.12)", () => {
  const src = part("function pgUrl(", "function pgSwipe(");
  const u = new Function(`${src}\nreturn {pgUrl:pgUrl,pgGridUrl:pgGridUrl,pgPlanImg:pgPlanImg};`)() as {
    pgUrl(s: string, h: string, id: string): string; pgGridUrl(s: string, h: string, on: boolean): string; pgPlanImg(x: { id: string; list?: string }): string;
  };
  it("адрес сетки — тот же лист плюс vse; переход на лист сетку из адреса убирает", () => {
    expect(u.pgGridUrl("?p=e001-aa&lang=en", "#plan", true)).toBe("?p=e001-aa&lang=en&vse=1#plan");
    expect(u.pgGridUrl("?p=e001-aa&vse=1", "", false)).toBe("?p=e001-aa");
    expect(u.pgUrl("?p=e001-aa&vse=1", "", "e002-bb")).toBe("?p=e002-bb");
    expect(u.pgPlanImg({ id: "e002-bb", list: "../img/e002-bb-list.jpg" })).toBe("../img/e002-bb-plan.jpg");
    expect(u.pgPlanImg({ id: "e002-bb" })).toBe("../img/e002-bb-plan.jpg");
  });
  it("плитка на каждый лист: лист, наш план, номер; текущий выделен", () => {
    const body = el("body") as El & { id?: string };
    const doc = { createElement: el, body, documentElement: { style: {} as Record<string, string> }, baseURI: "https://h/x/t/" };
    new Function("document", "$", "T", "S", "PL", "location", "pgUrl", "pgPlanImg", "gridClose", `${part("function gridShow(){", "function gridHide(){")}\ngridShow();`)(
      doc, () => null, (ru: string) => ru, { sheets: [{ id: "e001-aa", list: "../img/e001-aa-list.jpg" }, ...list.slice(1)] }, "e001-aa", { search: "?p=e001-aa" }, u.pgUrl, u.pgPlanImg, () => {});
    const [head, tiles] = body.kids[0]!.kids as [El, El];
    expect(texts(head)).toEqual(["Все листы · 3", "✕"]);
    expect(tiles.kids.map((a) => a.className)).toEqual(["pgT on", "pgT", "pgT"]);
    const imgs = (a: El) => a.kids.flatMap((w) => w.kids).map((i) => (i as El & { src?: string }).src);
    expect(imgs(tiles.kids[0]!)).toEqual(["https://h/x/img/e001-aa-list.jpg", "https://h/x/img/e001-aa-plan.jpg"]);
    expect(imgs(tiles.kids[1]!)).toEqual(["https://h/x/img/e002-bb-plan.jpg"]);   // без исходного листа — только план
    expect(tiles.kids.map((a) => texts(a).at(-1))).toEqual(["1", "2", "3"]);
  });
});
