import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { barHeights, barPercent, remainingPercent, spent, lowAtOf, packagesLeft, plan, plural, qtyForTier, quote, shortDate, uslugaName, stateOf, tiers, total14, usedPercent } from "@/lib/lk/limit-view";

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
    expect(usedPercent(0, 0)).toBe(0);
    expect(usedPercent(-3, 10)).toBe(100);
    expect(usedPercent(20, 10)).toBe(0);
  });
});

describe("сетка цен — по объёму покупаемого пакета (договор п. 2.1–2.2, владелец 25.12)", () => {
  it("ступени: 1–9 → 249, 10–49 → 199, 50–99 → 149, от 100 → 130, дальше по пакетам", () => {
    const t = tiers();
    expect(t.slice(0, 4).map((x) => [x.from, x.to, x.rub])).toEqual([[1, 9, 249], [10, 49, 199], [50, 99, 149], [100, 249, 130]]);
    expect(t.slice(0, 3).map((x) => x.label)).toEqual(["1–9", "10–49", "50–99"]);
    expect(t.at(-1)).toMatchObject({ from: 20000, to: null, rub: 50 });
    expect(t.map((x) => x.rub)).toEqual([...t.map((x) => x.rub)].sort((a, b) => b - a));   // чем больше — тем дешевле
  });

  it("плитка ступени ставит в счёт начало ступени", () => {
    expect([0, 1, 2, 3, 10].map((i) => qtyForTier(i))).toEqual([1, 10, 50, 100, 20000].map((x, i) => (i === 4 ? tiers()[10]!.from : x)));
  });

  it("расчёт: цена одна на весь пакет — по его объёму", () => {
    expect(quote(5)).toMatchObject({ qty: 5, unit: 249, sum: 1245 });
    expect(quote(10)).toMatchObject({ unit: 199, sum: 1990 });
    expect(quote(99).unit).toBe(149);
    expect(quote(100)).toMatchObject({ unit: 130, sum: 13000 });
    expect(quote(250)).toMatchObject({ unit: 120, sum: 30000 });
  });

  it("пример владельца: 100 штук стоят 130, а потом 5 штук — 249: прошлые покупки и месяц цену не меняют", () => {
    expect(quote(100).unit).toBe(130);
    expect(quote(5).unit).toBe(249);
    expect(quote(5000).unit).toBe(80);
  });

  it("подсказка «до следующей ступени»: покупка 40 → ещё 10 — и цена 149; на последней ступени подсказки нет", () => {
    expect(quote(40)).toMatchObject({ unit: 199, nextRub: 149, toNext: 10, nextFrom: 50 });
    expect(quote(30000)).toMatchObject({ nextRub: null, toNext: null });
  });

  it("в кабинете нет слов «месяц» и «тариф на месяц»", () => {
    for (const f of ["components/lk/LimitView.tsx", "components/lk/TopupDialog.tsx", "lib/lk/limit-view.ts"]) {
      const code = readFileSync(f, "utf8").split("\n").filter((l) => !l.trim().startsWith("//") && !l.trim().startsWith("*") && !l.trim().startsWith("/**")).join("\n");
      expect(code, f).not.toMatch(/месяц|monthBought|monthName|resetLabel/i);
    }
  });
});

describe("название услуги — по предмету договора", () => {
  it("«Распознавание планировки по фото в векторный чертёж (Пакет N шт.)», без «генерации 3D» и месяца", () => {
    expect(uslugaName(100)).toBe("Распознавание планировки по фото в векторный чертёж (Пакет 100 шт.)");
    expect(uslugaName(1000)).toBe("Распознавание планировки по фото в векторный чертёж (Пакет 1 000 шт.)");
    expect(uslugaName(10)).not.toMatch(/3D|генерац|месяц/i);
  });
});

describe("остаток по очереди пакетов — старый первым (договор п. 2.5)", () => {
  const rows = [
    { id: 7, kind: "paid" as const, qty: 100, price: 130, at: "2026-12-20T10:00:00Z" },
    { id: 3, kind: "test" as const, qty: 10, price: null, at: "2026-12-01T10:00:00Z" },
    { id: 9, kind: "paid" as const, qty: 5, price: 249, at: "2026-12-24T10:00:00Z" },
  ];
  it("порядок — по номеру журнала; расход 0 — всё цело", () => {
    const r = packagesLeft(rows, 0);
    expect(r.map((x) => [x.id, x.left])).toEqual([[3, 10], [7, 100], [9, 5]]);
  });
  it("расход 12 — тест (10) выбран, из пакета 100 списано 2, последний цел", () => {
    expect(packagesLeft(rows, 12).map((x) => x.left)).toEqual([0, 98, 5]);
  });
  it("расход 112 — второй выбран, из последнего списано 2; расход больше выданного — везде 0", () => {
    expect(packagesLeft(rows, 112).map((x) => x.left)).toEqual([0, 0, 3]);
    expect(packagesLeft(rows, 500).map((x) => x.left)).toEqual([0, 0, 0]);
    expect(packagesLeft(rows, -4).map((x) => x.left)).toEqual([10, 100, 5]);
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

describe("правки d1: полоса — остаток, столбики с числами", () => {
  it("полоса показывает остаток: 7 из 10 — 70 %, 1 из 10 — 10 %, 0 из 10 — 0 %, пакета нет — 0 %", () => {
    expect(remainingPercent(7, 10)).toBe(70);
    expect(remainingPercent(1, 10)).toBe(10);
    expect(remainingPercent(0, 10)).toBe(0);
    expect(remainingPercent(0, 0)).toBe(0);
  });
  it("«потрачено»: 10 − 7 = 3; не уходит в минус", () => {
    expect(spent(7, 10)).toBe(3);
    expect(spent(0, 10)).toBe(10);
    expect(spent(12, 10)).toBe(0);
  });
  it("столбик дня: самый высокий — 80 %, день с планировкой — не ниже 12 %, пустой — 0", () => {
    expect(barPercent(1, 5)).toBe(80);
    expect(barPercent(0.05, 1)).toBe(12);
    expect(barPercent(0, 0)).toBe(0);
  });
});
