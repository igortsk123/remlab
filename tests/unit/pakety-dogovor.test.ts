import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import PAKETY from "@/lib/partner-api/pakety.json";
import { packPrice } from "@/lib/partner-api/limit";
import { quote, tiers } from "@/lib/lk/limit-view";

// Z134, п. 7: сетка цен в договоре (docs/dogovor-etazhi/sobrat_dogovor.py, список `PRICES` — из него собирается таблица п. 2.1 договора) и сетка сайта
// (`lib/partner-api/pakety.json` — по ней считают кабинет, счёт, окно «Админ» и журнал) — одна и та же. Разошлись — тест красный: правят оба места разом.

const norm = (s: string): string => s.replace(/[\s\u00a0\u202f]+/g, " ").trim();

/** Строки таблицы договора: [«1–9», 249], … — из исходника генератора, без запуска Python. */
function contractGrid(): { label: string; rub: number }[] {
  const src = readFileSync("docs/dogovor-etazhi/sobrat_dogovor.py", "utf8");
  const m = /^PRICES\s*=\s*\[([\s\S]*?)\]\s*$/m.exec(src);
  if (!m) throw new Error("в sobrat_dogovor.py нет списка PRICES");
  const out = [...m[1]!.matchAll(/\(\s*'([^']+)'\s*,\s*'([^']+)'\s*\)/g)].map((x) => ({ label: norm(x[1]!), rub: Number(norm(x[2]!)) }));
  if (out.length === 0 || out.some((x) => !Number.isFinite(x.rub))) throw new Error("PRICES не разобран");
  return out;
}

/** Та же таблица из сетки сайта: «от N» → «N–(следующее−1)», последняя — «N и более», тысячи через пробел. */
function siteGrid(): { label: string; rub: number }[] {
  const th = (n: number) => String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
  const ot = PAKETY.ot;
  return ot.map((t, i) => ({ label: ot[i + 1] ? `${th(t.ot)}–${th(ot[i + 1]!.ot - 1)}` : `${th(t.ot)} и более`, rub: t.rub }));
}

describe("сетка цен: договор = сайт", () => {
  it("таблица п. 2.1 договора и pakety.json — те же ступени и те же цены", () => {
    expect(contractGrid()).toEqual(siteGrid());
  });

  it("кабинет (плитки сетки) и счёт берут ту же цену на границах каждой ступени", () => {
    const grid = contractGrid();
    expect(tiers().map((t) => t.rub)).toEqual(grid.map((g) => g.rub));
    for (const t of PAKETY.ot) {
      expect(packPrice(t.ot), `от ${t.ot}`).toBe(t.rub);
      expect(quote(t.ot).unit, `кабинет, от ${t.ot}`).toBe(t.rub);
      if (t.ot > 1) expect(packPrice(t.ot - 1), `перед ${t.ot}`).toBeGreaterThan(t.rub);   // на единицу меньше границы — ступень дороже
    }
  });

  it("разбор сам себя проверяет: подмена цены в договоре даёт расхождение (мутация сравнения)", () => {
    const g = contractGrid();
    const bad = g.map((x, i) => (i === 3 ? { ...x, rub: x.rub + 1 } : x));
    expect(bad).not.toEqual(siteGrid());
    expect(g.length).toBe(PAKETY.ot.length);
  });
});
