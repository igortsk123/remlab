import { describe, expect, it } from "vitest";
import { barHeights, currentTier, lowAtOf, plan, plural, quote, shortDate, stateOf, tiers, total14, usedLabel, usedPercent } from "@/lib/lk/limit-view";

// Кабинет партнёра → «Лимит» (кадры 4, 4а, 4б, 4г): подписи, цвет полосы, порог письма, ступени цен, столбики.

describe("слова по числу", () => {
  it("1 планировка, 2–4 планировки, 5–20 и 11–14 — планировок, 21 — планировка", () => {
    expect([1, 2, 4, 5, 11, 12, 14, 21, 22, 100, 101].map((n) => plural(n, "планировка", "планировки", "планировок"))).toEqual([
      "планировка", "планировки", "планировки", "планировок", "планировок", "планировок", "планировок", "планировка", "планировки", "планировок", "планировка",
    ]);
    expect(plan(250)).toBe("250\u00a0планировок");
    expect(plan(1000)).toBe("1\u00a0000\u00a0планировок");
  });
});

describe("цвет полосы и порог письма", () => {
  it("кадры: 7 из 10 — норма, 1 из 10 — мало, 0 из 10 — пакет кончился", () => {
    expect(stateOf(7, 10)).toBe("active");
    expect(stateOf(1, 10)).toBe("low");
    expect(stateOf(0, 10)).toBe("exhausted");
  });

  it("граница 15 % — та же, что у письма: 15 из 100 — мало, 16 из 100 — норма", () => {
    expect(stateOf(15, 100)).toBe("low");
    expect(stateOf(16, 100)).toBe("active");
  });

  it("«письмо придёт, когда останется N»: пакет 10 → 1, пакет 100 → 15, крошечный → не меньше 1", () => {
    expect(lowAtOf(10)).toBe(1);
    expect(lowAtOf(100)).toBe(15);
    expect(lowAtOf(250)).toBe(37);
    expect(lowAtOf(3)).toBe(1);
  });

  it("то, что на экране «мало», — ровно то, что обещано в подписи: остаток ≤ lowAt ⇔ «мало»", () => {
    for (const size of [10, 40, 100, 250, 1000]) {
      for (let rest = 1; rest <= size; rest++) expect(stateOf(rest, size) === "low").toBe(rest <= lowAtOf(size));
    }
  });
});

describe("полоса и подписи", () => {
  it("7 из 10 — 30 % израсходовано; 1 из 10 — 90 % и «мало»; 0 из 10 — 100 %; пакета нет — 0 %", () => {
    expect(usedPercent(7, 10)).toBe(30);
    expect(usedLabel(7, 10, "active")).toBe("30 % израсходовано");
    expect(usedLabel(1, 10, "low")).toBe("90 % израсходовано · мало");
    expect(usedLabel(0, 10, "exhausted")).toBe("100 % израсходовано");
    expect(usedPercent(0, 0)).toBe(0);
    expect(usedPercent(-3, 10)).toBe(100);
    expect(usedPercent(20, 10)).toBe(0);
  });
});

describe("ступени цен", () => {
  it("девять плиток, как в кадре; первая — «До 100», остальные — «От N»; цены по КП", () => {
    const t = tiers();
    expect(t.map((x) => x.label)).toEqual(["До 100", "От 100", "От 250", "От 500", "От 1\u00a0000", "От 2\u00a0000", "От 5\u00a0000", "От 10\u00a0000", "От 20\u00a0000"]);
    expect(t.map((x) => x.rub)).toEqual([149, 130, 120, 110, 100, 90, 80, 60, 50]);
  });

  it("нажатие на плитку подставляет размер ступени; на первую — небольшой пакет (меньше 100)", () => {
    const t = tiers();
    expect(t[0]!.qty).toBeLessThan(100);
    expect(t.slice(1).map((x) => x.qty)).toEqual([100, 250, 500, 1000, 2000, 5000, 10000, 20000]);
  });

  it("подсвечена ступень текущего размера: 10 → «До 100», 100 → «От 100», 249 → «От 100», 250 → «От 250», 30000 → последняя", () => {
    expect([10, 99, 100, 249, 250, 20000, 30000, 0].map(currentTier)).toEqual([0, 0, 1, 1, 2, 8, 8, 0]);
  });

  it("расчёт заявки: 250 × 120 = 30 000; 10 × 149 = 1 490; граница ступени — вся партия по новой цене", () => {
    expect(quote(250)).toEqual({ qty: 250, unit: 120, sum: 30000 });
    expect(quote(10)).toEqual({ qty: 10, unit: 149, sum: 1490 });
    expect(quote(99).unit).toBe(149);
    expect(quote(100)).toEqual({ qty: 100, unit: 130, sum: 13000 });
  });
});

describe("14 дней", () => {
  it("высоты — доля от самого высокого дня; нули — 0; пустой период — всё 0", () => {
    expect(barHeights([{ n: 0 }, { n: 2 }, { n: 4 }])).toEqual([0, 0.5, 1]);
    expect(barHeights([{ n: 0 }, { n: 0 }])).toEqual([0, 0]);
    expect(total14([{ n: 3 }, { n: 0 }, { n: 7 }])).toBe(10);
  });

  it("дата — «23 дек», по Лондону, без точки", () => {
    expect(shortDate("2026-12-23T14:20:00Z")).toBe("23 дек");
    expect(shortDate("2026-12-01T00:30:00Z")).toBe("1 дек");
  });
});
