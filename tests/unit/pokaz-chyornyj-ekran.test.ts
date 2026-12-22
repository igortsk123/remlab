// Z114 (владелец TG 4443/4455/4456): показ /test/try-pokaz/ — у части людей чёрный экран; страница при открытии просила три чужих тура.
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";

import { transformSync } from "esbuild";
import { afterEach, describe, expect, it, vi } from "vitest";

import { STRAZH } from "@/lib/trial/pokaz-sloy";
import { chitat, listyPokaza, obolochka } from "@/tools/etazhi-stranica/inject-pokaz";
// @ts-expect-error — .mjs без типов
import { listyBezFajlov, proveritPapku } from "@/tools/flat3d/sotnya-sheets.mjs";

type El = { id: string; hidden: boolean; className: string; innerHTML: string; kids: string[]; appendChild: (x: El | string) => El; onclick?: () => void; type?: string };
const tekst = (e: El): string => e.kids.join(" ");

/** Сторож в «браузере»: свои элементы, слушатели и часы; `ok` — основной скрипт дошёл до конца. */
function zapustit({ search = "?lang=ru", prod = null as null | { lang: string }, yazyk = "ru-RU" } = {}) {
  const el = (id: string): El => {
    const e: El = { id, hidden: true, className: id, innerHTML: "", kids: [], appendChild: (x) => { e.kids.push(typeof x === "string" ? x : tekst(x)); return e; } };
    return e;
  };
  const els = { empty: el("empty"), gruz: el("gruz"), gtext: el("gtext") };
  const slush: Record<string, () => void> = {};
  const win: Record<string, unknown> = { POKAZ_PROD: prod, addEventListener: (k: string, f: () => void) => { slush[`w:${k}`] = f; } };
  const doc = {
    getElementById: (id: string) => (els as Record<string, El>)[id] ?? null,
    createElement: () => el("x"),
    createTextNode: (s: string) => s,
    addEventListener: (k: string, f: () => void) => { slush[`d:${k}`] = f; },
  };
  // innerHTML="" в сторожe чистит содержимое: в «элементе» это kids
  for (const e of Object.values(els)) Object.defineProperty(e, "innerHTML", { set: () => { e.kids = []; }, get: () => "" });
  new Function("window", "document", "location", "navigator", STRAZH)(win, doc, { search, reload: () => {} }, { language: yazyk });
  const zvat = (k: string) => { const f = slush[k]; if (!f) throw new Error(`сторож не слушает ${k}`); f(); };
  return { els, win, zvat };
}

describe("Z114: чёрный экран показа", () => {
  afterEach(() => vi.useRealTimers());

  it("сторож — на ES5: разбирается любым браузером (контроль: ES2015 при той же проверке отклоняется)", () => {
    expect(() => transformSync(STRAZH, { target: "es5", loader: "js" })).not.toThrow();
    expect(() => transformSync("const a = () => 1;", { target: "es5", loader: "js" })).toThrow();
  });

  it("основной скрипт не дошёл до конца — к концу разбора страницы вместо пустоты сообщение и «Обновить страницу»", () => {
    vi.useFakeTimers();
    const { els, zvat } = zapustit();
    expect(els.gruz.hidden).toBe(false);                               // пока данных нет — «Загружаем…», а не тёмная пустота
    expect(tekst(els.gtext)).toBe("Загружаем…");
    zvat("d:DOMContentLoaded");
    vi.runAllTimers();
    expect(els.empty.hidden).toBe(false);
    expect(els.empty.className).toContain("beda");
    expect(tekst(els.empty)).toContain("Страница не открылась в этом браузере");
    expect(tekst(els.empty)).toContain("Обновить страницу");
    expect(els.gruz.hidden).toBe(true);
  });

  it("ошибка скрипта при загрузке — сообщение сразу, по-английски для EN", () => {
    vi.useFakeTimers();
    const { els, zvat } = zapustit({ search: "?lang=en" });
    expect(tekst(els.gtext)).toBe("Loading…");
    zvat("w:error");
    vi.runAllTimers();
    expect(tekst(els.empty)).toContain("The page did not open in this browser");
  });

  it("основной скрипт отработал — сторож молчит (и на ошибках после запуска тоже)", () => {
    vi.useFakeTimers();
    const { els, win, zvat } = zapustit();
    win.__POKAZ_OK = 1;
    zvat("d:DOMContentLoaded");
    zvat("w:error");
    vi.runAllTimers();
    expect(els.empty.hidden).toBe(true);
    expect(els.empty.kids).toEqual([]);
  });

  it("боевой тур: своей заглушки не ставит, язык — по туру", () => {
    vi.useFakeTimers();
    const { els, zvat } = zapustit({ search: "", prod: { lang: "en" } });
    expect(els.gruz.hidden).toBe(true);
    zvat("d:DOMContentLoaded");
    vi.runAllTimers();
    expect(tekst(els.empty)).toContain("The page did not open");
  });

  it("в оболочке сторож стоит ДО основного скрипта, отметка «дошёл» — в его конце; так же в боевом туре", () => {
    const c = chitat();
    for (const html of [obolochka(c), obolochka(c, { lang: "ru" })]) {
      const s = html.indexOf(STRAZH), glavnyj = html.indexOf("const T = window.POKAZ_I18N;"), ok = html.lastIndexOf(";window.__POKAZ_OK=1;</script>");
      expect(s).toBeGreaterThan(0);
      expect(s).toBeLessThan(glavnyj);
      expect(ok).toBeGreaterThan(glavnyj);
    }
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

  it("фото не пришло — «не загрузилось» и «Повторить» вместо пустоты; данных нет — плашка загрузки убирается", () => {
    const s = chitat().skript;
    expect(s).toContain("img.onerror = () => { S.fotoBeda = src; gruzka(); }");
    expect(s).toContain("const beda = (svoy && gz.oshibka) || fotoBeda");
    expect(s).toMatch(/\.catch\(e => \{ \$\('gruz'\)\.hidden = true; \$\('empty'\)\.hidden = false;/);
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
