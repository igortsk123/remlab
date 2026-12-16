import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ССЫЛКИ В МАГАЗИН — ТОЛЬКО В НОВОЙ ВКЛАДКЕ (владелец TG 6082, T-20261216-pokaz-zam, раздел Г).
// Страница показа держит план и 3D: уход по ссылке в той же вкладке теряет их. Сторож смотрит исходники оболочки показа и /demo:
// любая строка, где ссылка на товар (`itemUrl(…)`, `q.url`, `x.url`, `/go/`) стоит в `<a …>` / `el('a', …)`, обязана нести
// `target="_blank"` и `rel` с `noopener`; любой `window.open(` на товар — `'_blank'` и `noopener`.
const FILES = [
  "tools/scout/flat215-demo/index.html",
  "tools/etazhi-stranica/pokaz-obolochka.js",
  "tools/etazhi-stranica/pokaz-vid.js",
  "tools/etazhi-stranica/pokaz-foto.js",
  "tools/etazhi-stranica/pokaz-shtorka.js",
  "tools/etazhi-stranica/pokaz-telo.html",
];
const LINK_SRC = /itemUrl\(|\bq\.url\b|\bx\.url\b|\/go\//;

function lines(path: string) {
  return readFileSync(path, "utf8").split("\n").map((text, i) => ({ text, n: i + 1 }));
}

describe("ссылки в магазин — новая вкладка", () => {
  for (const f of FILES) {
    it(`${f}: ссылка на товар в <a> — target=_blank + noopener`, () => {
      const bad = lines(f)
        .filter(({ text }) => LINK_SRC.test(text))
        .filter(({ text }) => /<a\b[^>]*href=|el\('a',\s*\{[^}]*href:/.test(text))
        .filter(({ text }) => !(/target[=:]\s*["']?_blank/.test(text) && /rel[=:]\s*["'][^"']*noopener/.test(text)))
        .map(({ n, text }) => `${f}:${n}: ${text.trim().slice(0, 120)}`);
      expect(bad).toEqual([]);
    });

    it(`${f}: window.open — '_blank' и noopener`, () => {
      const bad = lines(f)
        .filter(({ text }) => /window\.open\(/.test(text))
        .filter(({ text }) => !(/'_blank'/.test(text) && /noopener/.test(text)))
        .map(({ n, text }) => `${f}:${n}: ${text.trim().slice(0, 120)}`);
      expect(bad).toEqual([]);
    });

    it(`${f}: на товар нет перехода в этой же вкладке (location = url)`, () => {
      const bad = lines(f)
        .filter(({ text }) => /location(\.href)?\s*=[^=]|location\.(assign|replace)\(/.test(text) && LINK_SRC.test(text))
        .map(({ n, text }) => `${f}:${n}: ${text.trim().slice(0, 120)}`);
      expect(bad).toEqual([]);
    });
  }

  it("сторож не пустой: ссылок в магазин в исходниках не меньше десятка", () => {
    const all = FILES.flatMap((f) => lines(f)).filter(({ text }) => LINK_SRC.test(text) && /target[=:]\s*["']?_blank|'_blank'/.test(text));
    expect(all.length).toBeGreaterThanOrEqual(10);
  });
});
