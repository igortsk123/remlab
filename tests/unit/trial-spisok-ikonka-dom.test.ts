// Z1930 (доработка по замечанию приёмки p17, п.2): вставка значка в страницу на ПОДДЕЛЬНОМ DOM — без браузера и без jsdom.
// Берём настоящий код страницы (`trThPic`, `trThIconFill`, `trThumbs`) и отдаём ему маленькую подделку document/LIVE.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (n: string) => {
  const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return html.slice(a, b);
};
const between = (from: string, to: string) => {
  const a = html.indexOf(from), b = html.indexOf(to, a + 1);
  if (a < 0 || b < a) throw new Error(`в странице нет отрезка «${from}»`);
  return html.slice(a, b);
};

type El = {
  dataset: Record<string, string>; cls: Set<string>; attrs: Record<string, string>; innerHTML: string;
  classList: { add: (c: string) => void }; setAttribute: (k: string, v: string) => void; removeAttribute: (k: string) => void;
  replaceWith: (n: unknown) => void; replacedBy?: unknown;
};
const mkEl = (ix: number, key: string, role: string): El => {
  const e: El = {
    dataset: { th: String(ix), thk: key, role }, cls: new Set(["noimg-sm", "tr-thph"]), attrs: { "aria-hidden": "true" }, innerHTML: "",
    classList: { add: (c) => { e.cls.add(c); } },
    setAttribute: (k, v) => { e.attrs[k] = v; }, removeAttribute: (k) => { delete e.attrs[k]; },
    replaceWith: (n) => { e.replacedBy = n; },
  };
  return e;
};

// страница: блоки значка + три функции + счётчик опросов; снаружи — подделки того, что страница берёт из окружения
function build(opts: { en?: boolean; live?: { ok: boolean; state: string; scene?: { thumbs: (ix: number[], px: number) => string[] }; canvas?: { isConnected: boolean } } } = {}) {
  const els: El[] = [];
  const timers: Array<() => void> = [];
  const doc = {
    querySelectorAll: (sel: string) => els.filter((e) => e.dataset.th !== undefined && (!sel.includes(":not(.tr-thico)") || !e.cls.has("tr-thico"))),
    querySelector: () => els.find((e) => e.dataset.th !== undefined) ?? null,
    createElement: () => ({ className: "", alt: "", src: "" }),
  };
  const items: Array<{ id: string }> = [];
  const TR_TH = new Map<string, string>();
  const src = [
    ["TIPRU", "TRICON", "TRTHICO"].map(cut).join("\n"),
    between("// плитка без фото и без снимка модели", "function trRowHtml"),
    between("let _trThT=0, _trThN=0;", "\n}\n") + "\n}\n",
  ].join("\n");
  const make = new Function(
    "document", "items", "skuOf", "trThKey", "TR_TH", "TR_EN", "escHtml", "TRIAL", "LIVE", "setTimeout", "clearTimeout",
    `${src}\nreturn {trThPic, trThumbs, trThIconFill, n: () => _trThN};`,
  );
  const api = make(
    doc, items, () => ({}), (s: { key?: string }) => s.key ?? "",
    TR_TH, () => !!opts.en, (v: string) => String(v), () => true,
    opts.live ?? { ok: false, state: "loading" }, (f: () => void) => { timers.push(f); return timers.length; }, () => {},
  ) as { trThPic: (own: unknown, role: string) => string; trThumbs: (again?: boolean) => void; trThIconFill: (e: El, r: string) => void; n: () => number };
  return { api, els, items, TR_TH, timers };
}

describe("значок в списке тура на подделке DOM (Z1930, п.2 приёмки)", () => {
  it("ковёр: предмета нет в расстановке — плитка сразу со значком (svg, подпись), без data-th и без ожидания снимка", () => {
    const { api } = build();
    const h = api.trThPic(null, "ковёр");
    expect(h).toContain("tr-thico");
    expect(h).toContain("<svg ");
    expect(h).toContain('title="Фото пока нет"');
    expect(h).toContain('role="img"');
    expect(h).not.toContain("data-th");
  });

  it("подпись значка — на языке страницы (EN)", () => {
    const { api } = build({ en: true });
    expect(api.trThPic(null, "rug")).toContain('title="No photo yet"');
  });

  it("предмет с моделью и без снимка: пустая плитка ждёт снимок (data-th, роль в data-role), значка ещё нет", () => {
    const { api, items } = build();
    const own = { id: "a", sku: { name: "Шкаф", key: "m1|100|50|80" } };
    items.push(own);
    const h = api.trThPic(own, "шкаф");
    expect(h).toContain('data-th="0"');
    expect(h).toContain('data-role="шкаф"');
    expect(h).not.toContain("tr-thico");
    expect(h).not.toContain("<svg");
  });

  it("снимок уже есть — картинка, не значок", () => {
    const { api, items, TR_TH } = build();
    const own = { id: "a", sku: { name: "Тахта", key: "m2|200|90|80" } };
    items.push(own); TR_TH.set("m2|200|90|80", "data:image/png;base64,AAAA");
    const h = api.trThPic(own, "тахта");
    expect(h.startsWith('<img class="tr-th ld"')).toBe(true);
    expect(h).not.toContain("tr-thico");
  });

  it("опросы без снимка: значок появляется только после трёх неудачных опросов (на четвёртом вызове), один раз, с подписью и ролью svg", () => {
    const { api, els } = build();
    const e = mkEl(0, "m1|100|50|80", "шкаф"); els.push(e);
    api.trThumbs();                                   // опрос 1
    api.trThumbs(true);                               // 2
    api.trThumbs(true);                               // 3
    expect(e.cls.has("tr-thico")).toBe(false);
    expect(e.innerHTML).toBe("");
    api.trThumbs(true);                               // 4: счётчик дошёл до 3 — значок
    expect(e.cls.has("tr-thico")).toBe(true);
    expect(e.innerHTML.startsWith("<svg ")).toBe(true);
    expect(e.attrs.title).toBe("Фото пока нет");
    expect(e.attrs.role).toBe("img");
    expect(e.attrs["aria-label"]).toBe("Фото пока нет");
    expect("aria-hidden" in e.attrs).toBe(false);
    const once = e.innerHTML;
    api.trThumbs(true);                               // значок не перерисовывается заново
    expect(e.innerHTML).toBe(once);
  });

  it("снимок пришёл позже значка: плитка заменяется картинкой, снимок запоминается", () => {
    const live = { ok: true, state: "ready", scene: { thumbs: () => [""] }, canvas: { isConnected: true } };
    const { api, els, TR_TH } = build({ live });
    const e = mkEl(0, "m1|100|50|80", "шкаф"); els.push(e);
    api.trThumbs(); api.trThumbs(true); api.trThumbs(true); api.trThumbs(true);
    expect(e.cls.has("tr-thico")).toBe(true);        // снимка нет — значок
    live.scene.thumbs = () => ["data:image/png;base64,BBBB"];
    // сцена ответила: плитка (даже со значком) заменяется картинкой; подключаем её обратно в выборку
    e.cls.delete("tr-thico");
    api.trThumbs(true);
    const im = e.replacedBy as { className: string; src: string };
    expect(im.className).toBe("tr-th ld");
    expect(im.src).toBe("data:image/png;base64,BBBB");
    expect(TR_TH.get("m1|100|50|80")).toBe("data:image/png;base64,BBBB");
  });

  it("опрос не бесконечный: после 40 раз таймер больше не ставится", () => {
    const { api, els, timers } = build();
    els.push(mkEl(0, "m1|100|50|80", "шкаф"));
    api.trThumbs();
    for (let i = 0; i < 60; i++) api.trThumbs(true);
    // страница считает ВСЕ вызовы (`++_trThN<40`), поэтому n() после 61 ручного вызова = 61 — это не ошибка; важно число ПОСТАВЛЕННЫХ таймеров
    expect(timers.length).toBeLessThanOrEqual(40);
    const before = timers.length;
    api.trThumbs(true);
    expect(timers.length).toBe(before);
  });
});
