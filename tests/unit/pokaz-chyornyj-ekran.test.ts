// Z114 (владелец TG 4443/4455/4456/4507/4508): показ /test/try-pokaz/ — у части людей пустой экран; страница при открытии просила три чужих тура.
// При любом сбое — карточка с кодом, шагом, браузером, WebGL и временем; первый ответ маленький (обрыв связи после ~16 КБ).
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { gzipSync } from "node:zlib";

import { transformSync } from "esbuild";
import { afterEach, describe, expect, it, vi } from "vitest";

import { metka, obolochkaFaily, STRAZH, VYNOS } from "@/lib/trial/pokaz-sloy";
import { chitat, listyPokaza, obolochka } from "@/tools/etazhi-stranica/inject-pokaz";
// @ts-expect-error — .mjs без типов
import { listyBezFajlov, proveritPapku } from "@/tools/flat3d/sotnya-sheets.mjs";

/** Узел игрушечного DOM: ровно то, чем пользуется сторож. */
type Uz = {
  tag: string; id: string; hidden: boolean; className: string; type?: string; style: { cssText: string }; attrs: Record<string, string>;
  deti: (Uz | string)[]; parentNode: Uz | null; onclick?: () => void;
  appendChild: (x: Uz | string) => Uz | string; removeChild: (x: Uz) => void; setAttribute: (k: string, v: string) => void; innerHTML: string;
  getContext?: () => unknown;
};
const tekst = (u: Uz | string): string => (typeof u === "string" ? u : u.deti.map(tekst).join(" "));
function uz(tag: string, id = ""): Uz {
  const u: Uz = {
    tag, id, hidden: false, className: "", style: { cssText: "" }, attrs: {}, deti: [], parentNode: null,
    appendChild: (x) => { if (typeof x !== "string") x.parentNode = u; u.deti.push(x); return x; },
    removeChild: (x) => { u.deti = u.deti.filter((d) => d !== x); x.parentNode = null; },
    setAttribute: (k, v) => { u.attrs[k] = v; },
    get innerHTML() { return ""; }, set innerHTML(_v: string) { u.deti = []; },
  };
  return u;
}
const najti = (u: Uz, id: string): Uz | null => {
  if (u.id === id) return u;
  for (const d of u.deti) if (typeof d !== "string") { const f = najti(d, id); if (f) return f; }
  return null;
};
const knopka = (u: Uz, nadpis: string): Uz => {
  const vse: Uz[] = [];
  const obhod = (x: Uz) => { if (x.tag === "button") vse.push(x); x.deti.forEach((d) => typeof d !== "string" && obhod(d)); };
  obhod(u);
  const k = vse.find((b) => tekst(b) === nadpis);
  if (!k) throw new Error(`нет кнопки «${nadpis}»`);
  return k;
};
const EDGE = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.2903.86";

/** Сторож в «браузере»: свой DOM, слушатели и часы. `vynos` — страница маленьким первым ответом (класс `pz-gruz`). */
function zapustit({ search = "?lang=ru", prod = null as null | { lang: string }, yazyk = "ru-RU", vynos = false, webgl = true } = {}) {
  const html = uz("html"), body = uz("body"), view = uz("main", "view");
  html.className = vynos ? "pz-gruz" : "";
  html.appendChild(body);
  const gruz = uz("div", "gruz"), gtext = uz("b", "gtext"), empty = uz("div", "empty");
  gruz.hidden = empty.hidden = true;
  gruz.appendChild(gtext); view.appendChild(empty); view.appendChild(gruz); body.appendChild(view);
  const slush: Record<string, (ev?: unknown) => void> = {};
  let perezagruzka = 0;
  const win: Record<string, unknown> = { POKAZ_PROD: prod, addEventListener: (k: string, f: (ev?: unknown) => void) => { slush[`w:${k}`] = f; } };
  const doc = {
    documentElement: html, body,
    getElementById: (id: string) => najti(html, id),
    createElement: (t: string) => {
      const u = uz(t);
      if (t === "canvas") u.getContext = () => (webgl ? { getExtension: () => ({ loseContext: () => {} }) } : null);
      return u;
    },
    createTextNode: (s: string) => s,
    addEventListener: (k: string, f: (ev?: unknown) => void) => { slush[`d:${k}`] = f; },
  };
  new Function("window", "document", "location", "navigator", STRAZH)(win, doc,
    { search, pathname: "/test/try-pokaz/", reload: () => { perezagruzka++; } }, { language: yazyk, userAgent: EDGE });
  const zvat = (k: string, ev?: unknown) => { const f = slush[k]; if (!f) throw new Error(`сторож не слушает ${k}`); f(ev); };
  const karta = () => najti(html, "pokaz-oshibka");
  const P = win.pokazOshibka as ((o: Record<string, unknown>) => void) & { ubrat: (kod?: string) => void };
  const S = win.pokazStrazh as { css: () => void; ok: () => void };
  return { html, body, view, gruz, gtext, empty, win, zvat, karta, P, S, perezagruzka: () => perezagruzka };
}

describe("Z114: сторож и карточка ошибки показа", () => {
  afterEach(() => vi.useRealTimers());

  it("сторож — на ES5 и без обратных косых: разбирается любым браузером (контроль: ES2015 при той же проверке отклоняется)", () => {
    expect(() => transformSync(STRAZH, { target: "es5", loader: "js" })).not.toThrow();
    expect(() => transformSync("const a = () => 1;", { target: "es5", loader: "js" })).toThrow();
    expect(STRAZH).not.toContain("\\");   // строка живёт в шаблоне TS: «\b», «\/» и т. п. тихо испортились бы
  });

  it("скрипт не дошёл до конца — к концу разбора карточка на весь экран: код, шаг, сбой, браузер, WebGL, время, «Обновить»", () => {
    vi.useFakeTimers();
    const s = zapustit();
    expect(s.gruz.hidden).toBe(false);                                 // пока данных нет — «Загружаем…», а не пустота
    expect(tekst(s.gtext)).toBe("Загружаем…");
    s.zvat("d:DOMContentLoaded");
    vi.advanceTimersByTime(1);
    const k = s.karta()!;
    expect(k).toBeTruthy();
    expect(k.parentNode).toBe(s.html);                                 // поверх всего, не внутри скрытого тела
    expect(k.attrs["data-kod"]).toBe("E-SKRIPT-NE-DOSHEL");
    const t = tekst(k);
    for (const ozh of ["Страница не открылась", "Код: E-SKRIPT-NE-DOSHEL", "Шаг: скрипт страницы", "Сбой: скрипт страницы не выполнился до конца",
      "Браузер: Edge 131.0.2903.86, Windows", "WebGL: есть", "Адрес: /test/try-pokaz/?lang=ru"]) expect(t).toContain(ozh);
    expect(t).toMatch(/Время: \d\d\.\d\d\.\d{4} \d\d:\d\d:\d\d UTC[+-]\d/);
    expect(k.style.cssText).toContain("background:#faf6f0");            // светлая
    expect(s.gruz.hidden).toBe(true);
    knopka(k, "Обновить").onclick!();
    expect(s.perezagruzka()).toBe(1);
  });

  it("синтаксис не разобран (старый браузер) — E-SKRIPT с местом ошибки и советом обновить браузер; по-английски для EN; без WebGL — «no»", () => {
    vi.useFakeTimers();
    const s = zapustit({ search: "?lang=en", webgl: false });
    expect(tekst(s.gtext)).toBe("Loading…");
    s.zvat("w:error", { target: s.win, message: "Uncaught SyntaxError: Unexpected token '?.'", filename: "https://x/test/try-pokaz/pokaz-skript.js?v=1", lineno: 260 });
    const t = tekst(s.karta()!);
    for (const ozh of ["The page did not open", "browser seems outdated", "Code: E-SKRIPT", "Unexpected token '?.' (pokaz-skript.js:260)", "WebGL: no"]) expect(t).toContain(ozh);
  });

  it("файл скрипта не загрузился — E-SKRIPT-SET с именем файла; картинка не загрузилась — сторож молчит (это дело скрипта страницы)", () => {
    const s = zapustit();
    s.zvat("w:error", { target: { tagName: "IMG", src: "foto/1.jpg" } });
    expect(s.karta()).toBeNull();
    s.zvat("w:error", { target: { tagName: "SCRIPT", src: "https://x/test/try-pokaz/pokaz-skript.js?v=ab12" } });
    expect(tekst(s.karta()!)).toContain("Код: E-SKRIPT-SET");
    expect(tekst(s.karta()!)).toContain("не загрузился файл pokaz-skript.js");
  });

  it("основной скрипт отработал — сторож молчит (и на ошибках после запуска, и через 25 с)", () => {
    vi.useFakeTimers();
    const s = zapustit();
    s.S.ok();
    expect(s.win.__POKAZ_OK).toBe(1);
    s.zvat("d:DOMContentLoaded");
    s.zvat("w:error", { target: s.win, message: "TypeError: x" });
    s.zvat("w:unhandledrejection", { reason: new Error("y") });
    vi.runAllTimers();
    expect(s.karta()).toBeNull();
  });

  it("маленький первый ответ: тело скрыто под «Загружаем…»; 25 с без файлов — E-DOLGO; файлы пришли позже — карточка и заглушка уходят", () => {
    vi.useFakeTimers();
    const s = zapustit({ vynos: true });
    expect(s.gruz.hidden).toBe(true);                                  // своя заглушка поверх, а не плашка тела
    expect(tekst(najti(s.html, "pokaz-zhdu")!)).toBe("Загружаем…");
    vi.advanceTimersByTime(24_000);
    expect(s.karta()).toBeNull();
    vi.advanceTimersByTime(1_500);
    expect(s.karta()!.attrs["data-kod"]).toBe("E-DOLGO");
    expect(tekst(s.karta()!)).toContain("за 25 с не пришло: оформление, скрипт");
    expect(tekst(s.karta()!)).toContain("Связь обрывается или очень медленная");
    expect(najti(s.html, "pokaz-zhdu")).toBeNull();
    s.S.css();
    expect(s.karta()).not.toBeNull();                                  // скрипта ещё нет
    s.S.ok();
    expect(s.karta()).toBeNull();
    expect(s.html.className).not.toContain("pz-gruz");
  });

  it("маленький первый ответ: оформление не загрузилось — E-OFORM", () => {
    const s = zapustit({ vynos: true });
    s.zvat("w:error", { target: { tagName: "LINK", href: "https://x/test/try-pokaz/pokaz-oform.css?v=1" } });
    expect(tekst(s.karta()!)).toContain("Шаг: оформление");
    expect(tekst(s.karta()!)).toContain("не загрузился файл pokaz-oform.css");
  });

  it("мягкая карточка (фото, 3D) — поверх вида, с «Повторить»; тот же код не дублируется; ubrat(код) убирает только свою; на весь экран — не перекрывается мягкой", () => {
    const s = zapustit();
    s.S.ok();
    let povtor = 0;
    s.P({ shag: "foto", kod: "E-FOTO", tekst: "не загрузился снимок 1.jpg", myagko: true, mesto: s.view, povtor: () => { povtor++; } });
    s.P({ shag: "foto", kod: "E-FOTO", tekst: "ещё раз", myagko: true, mesto: s.view });
    const k = s.karta()!;
    expect(k.parentNode).toBe(s.view);
    expect(s.view.deti.filter((d) => typeof d !== "string" && d.id === "pokaz-oshibka")).toHaveLength(1);
    expect(tekst(k)).toContain("Не загрузилось");
    expect(tekst(k)).toContain("Шаг: фото");
    s.P.ubrat("E-3D");
    expect(s.karta()).toBe(k);
    knopka(k, "Повторить").onclick!();
    expect(povtor).toBe(1);
    expect(s.karta()).toBeNull();
    s.P({ shag: "dannye", kod: "E-DANNYE", tekst: "pokaz.json 404" });
    s.P({ shag: "3d", kod: "E-3D", tekst: "x", myagko: true, mesto: s.view });
    expect(s.karta()!.attrs["data-kod"]).toBe("E-DANNYE");
    expect(tekst(s.karta()!)).toContain("Шаг: данные квартиры");
  });

  it("боевой тур: своей заглушки не ставит, язык — по туру", () => {
    vi.useFakeTimers();
    const s = zapustit({ search: "", prod: { lang: "en" } });
    expect(s.gruz.hidden).toBe(true);
    s.zvat("d:DOMContentLoaded");
    vi.advanceTimersByTime(1);
    expect(tekst(s.karta()!)).toContain("The page did not open");
  });

  it("одной страницей (ветки, боевой тур): сторож ДО основного скрипта, «дошёл» — в его конце", () => {
    const c = chitat();
    for (const html of [obolochka(c), obolochka(c, { lang: "ru" })]) {
      const s = html.indexOf(STRAZH), glavnyj = html.indexOf("const T = window.POKAZ_I18N;"), ok = html.lastIndexOf("window.pokazStrazh.ok()");
      expect(s).toBeGreaterThan(0);
      expect(s).toBeLessThan(glavnyj);
      expect(ok).toBeGreaterThan(glavnyj);
    }
  });

  it("маленький первый ответ: index.html меньше 14 КБ (сжатый — меньше 6 КБ), сторож в <head> до оформления, файлы с меткой версии", () => {
    const c = chitat();
    const f = obolochkaFaily(c);
    expect(Object.keys(f).sort()).toEqual(["index.html", VYNOS.css, VYNOS.js].sort());
    const ix = f["index.html"]!;
    expect(Buffer.byteLength(ix)).toBeLessThan(14_000);          // кириллица — по 2 байта
    expect(gzipSync(ix, { level: 6 }).length).toBeLessThan(6_000);   // вместе с TLS (≈ 5 КБ) — под порогом обрыва ≈ 16 КБ
    expect(ix).toContain('<html lang="ru" class="pz-gruz">');
    expect(ix).toContain("<title>");
    const s = ix.indexOf(STRAZH), link = ix.indexOf(`href="${VYNOS.css}?v=${metka(c.css)}" media="print" onload="this.media='all';window.pokazStrazh&&pokazStrazh.css()"`);
    expect(s).toBeGreaterThan(0);
    expect(s).toBeLessThan(ix.indexOf("</head>"));
    expect(link).toBeGreaterThan(s);
    expect(ix).toContain(`<script src="${VYNOS.js}?v=${metka(f[VYNOS.js]!)}"></script>`);
    expect(ix).not.toContain("const T = window.POKAZ_I18N;");          // основной скрипт — не в первом ответе
    expect(f[VYNOS.css]).toBe(c.css);
    expect(f[VYNOS.js]!.startsWith("window.POKAZ_I18N={")).toBe(true);
    expect(f[VYNOS.js]!.trimEnd().endsWith("window.pokazStrazh?window.pokazStrazh.ok():(window.__POKAZ_OK=1);")).toBe(true);
    expect(metka("a")).not.toBe(metka("b"));
  });

  it("под фото и 3D — светлый фон: пока данные и фото в пути, экран не чёрный", () => {
    const css = chitat().css;
    const fon = (sel: string) => {
      const m = css.match(new RegExp(`(^|\\n)\\${sel}\\{[^}]*background:#([0-9a-f]{6})`, "i"));
      expect(m, sel).toBeTruthy();
      const h = m![2]!;
      return [0, 2, 4].map((i) => parseInt(h.slice(i, i + 2), 16)).reduce((a, b) => a + b, 0) / (3 * 255);
    };
    expect(fon(".view")).toBeGreaterThan(0.8);
    expect(fon(".empty")).toBeGreaterThan(0.8);
  });

  it("скрипт страницы шлёт в карточку: данные квартиры (E-DANNYE), фото и 3D (E-FOTO…, E-3D…); страница 3D отдаёт причину сбоя строкой", () => {
    const c = chitat();
    expect(c.skript).toContain("img.onerror = () => { S.fotoBeda = src; gruzka(); }");
    expect(c.skript).toContain("window.pokazOshibka({shag: 'dannye', kod: 'E-DANNYE'");
    expect(c.skript).toContain("const kod = fotoBeda ? 'E-FOTO' : beda ? 'E-3D' : !dolgo ? '' : foto ? 'E-FOTO-DOLGO' : turSboj ? 'E-3D-SKRIPT' : 'E-3D-DOLGO';");
    expect(c.skript).toContain("$('d3').dataset.lang = ''; gzOt = 0; drawView();");
    expect(c.vid).toContain("oshibka = l.textContent.slice(0, 160);");
    expect(c.vid).not.toMatch(/oshibka = true/);
  });
});

describe("Z114: список туров показа — только тур показа и только с файлами", () => {
  it("listyPokaza: один тур; картинка листа — только если файл есть; тура нет — ошибка", () => {
    expect(listyPokaza("e089-aa", () => true, () => false)).toEqual({ sheets: [{ id: "e089-aa" }], index: "../" });
    expect(listyPokaza("e089-aa", () => true, () => true).sheets).toEqual([{ id: "e089-aa", list: "../img/e089-aa-list.jpg" }]);
    expect(() => listyPokaza("e089-aa", () => false, () => true)).toThrow(/нет в папке/);
    expect(() => listyPokaza("", () => true, () => true)).toThrow();
  });

  it("listyBezFajlov: тур без t/d и лист без картинки названы; честный список — пусто", () => {
    const j = { sheets: [{ id: "e088-bb", list: "../img/e088-bb-list.jpg" }, { id: "e089-aa", list: "../img/e089-aa-list.jpg" }, { id: "e090-cc" }] };
    const bad = listyBezFajlov(j, (id: string) => id === "e089-aa", () => false);
    expect(bad).toEqual(["e088-bb: нет t/d/e088-bb.json", "e088-bb: нет исходного листа ../img/e088-bb-list.jpg", "e089-aa: нет исходного листа ../img/e089-aa-list.jpg", "e090-cc: нет t/d/e090-cc.json"]);
    expect(listyBezFajlov({ sheets: [{ id: "e089-aa" }] }, () => true, () => false)).toEqual([]);
    expect(listyBezFajlov({}, () => true, () => true)).toHaveLength(1);
  });

  it("proveritPapku: как на проде 22.12 (100 листов, файлы одного) — брак; после listyPokaza — чисто", () => {
    const root = mkdtempSync(path.join(tmpdir(), "z114-"));
    try {
      mkdirSync(path.join(root, "t", "d"), { recursive: true });
      writeFileSync(path.join(root, "t", "d", "e089-aa.json"), "{}");
      const sto = { sheets: ["e088-bb", "e089-aa", "e090-cc"].map((id) => ({ id, list: `../img/${id}-list.jpg` })), index: "../" };
      writeFileSync(path.join(root, "t", "sheets.json"), JSON.stringify(sto));
      expect(proveritPapku(root)).toHaveLength(5);
      writeFileSync(path.join(root, "t", "sheets.json"), JSON.stringify(listyPokaza("e089-aa", () => true, () => false)));
      expect(proveritPapku(root)).toEqual([]);
    } finally { rmSync(root, { recursive: true, force: true }); }
  });
});
