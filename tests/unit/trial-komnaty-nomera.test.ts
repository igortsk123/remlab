import { describe, expect, it } from "vitest";

import { trialKomnatyDoc } from "@/contracts/trial";

// T-nomera-komnat (совет 96 ❓2): номер комнаты и точка подписи на листе — в строке документа Э2 (`komnaty_tablica.ekran`), из них кружки на листе.
const cell = { v: 3.2, yellow: false, why: null, src: "plan" as const };
const row = { n: 0, name: "2 · Спальня", outside: false, cells: { dlina: cell, shirina: cell, ploshchad: cell } };
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [row], total: { name: "Общая площадь", cell, living: null }, asks: [],
};

describe("номера комнат в документе Э2", () => {
  it("metka и pt не срезаются при приёме; без них — старый документ как был", () => {
    const d = trialKomnatyDoc.parse({ ...DOC, rows: [{ ...row, metka: "2а", pt: [600, 200.5] }] });
    expect(d.rows[0]?.metka).toBe("2а");
    expect(d.rows[0]?.pt).toEqual([600, 200.5]);
    const old = trialKomnatyDoc.parse(DOC);
    expect(old.rows[0]).toBeDefined();
    expect(old.rows[0]?.metka).toBeUndefined();
    expect(old.rows[0]?.pt).toBeUndefined();
  });
  it("точка — только внутри сетки листа 0–1000, номер — не пустой и короткий", () => {
    for (const bad of [{ metka: "" }, { metka: "123456789" }, { pt: [-1, 5] }, { pt: [5, 1001] }, { pt: [5] }]) {
      expect(trialKomnatyDoc.safeParse({ ...DOC, rows: [{ ...row, ...bad }] }).success).toBe(false);
    }
  });
});
