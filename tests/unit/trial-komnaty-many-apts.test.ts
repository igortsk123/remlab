import { describe, expect, it } from "vitest";

import { KOMNATY_COMMENT_MAX, trialKomnatyDoc, trialKomnatyGoIn } from "@/contracts/trial";
import { textOf } from "@/lib/trial/i18n";

// T-pravila-98-dobavki (otvet-98б § 5 п.2): несколько квартир на листе — признак в документе Э2, комментарий в «Далее», слова RU/EN.
const cell = { v: 3.2, yellow: false, why: null, src: "plan" as const };
const DOC = {
  v: 1, title: ["Вот что удалось найти на плане."], cols: ["Комната", "Длина", "Ширина", "Площадь"], note: null, empty: null,
  rows: [{ n: 0, name: "Кухня", outside: false, cells: { dlina: cell, shirina: cell, ploshchad: cell } }],
  total: { name: "Общая площадь", cell, living: null }, asks: [],
};
const GO = { k: "K".repeat(22), request_id: "go-00000001", pravki: [] };

describe("несколько квартир на Э2", () => {
  it("документ: manyApts — необязательный признак (нет поля — старый документ принимается, поля в результате нет)", () => {
    const old = trialKomnatyDoc.parse(DOC);
    expect(old.manyApts).toBeUndefined();
    expect(trialKomnatyDoc.parse({ ...DOC, manyApts: true }).manyApts).toBe(true);
    expect(trialKomnatyDoc.safeParse({ ...DOC, manyApts: "да" }).success).toBe(false);
  });
  it("«Далее»: comment — по желанию, обрезается по краям, не длиннее предела; без него тело как раньше", () => {
    expect(trialKomnatyGoIn.parse(GO)).toEqual(GO);
    expect(trialKomnatyGoIn.parse({ ...GO, comment: "  слева, красный контур " }).comment).toBe("слева, красный контур");
    expect(trialKomnatyGoIn.safeParse({ ...GO, comment: "x".repeat(KOMNATY_COMMENT_MAX) }).success).toBe(true);
    expect(trialKomnatyGoIn.safeParse({ ...GO, comment: "x".repeat(KOMNATY_COMMENT_MAX + 1) }).success).toBe(false);
  });
  it("слова строки: RU — слово владельца (TG 2310), EN — отдельным текстом, поле и подсказка есть в обоих языках", () => {
    const ru = textOf("ru").komnaty;
    const en = textOf("en").komnaty;
    expect(ru.manyApts).toBe("Возможно, на планировке несколько квартир — оставьте комментарий, как найти вашу");
    expect(en.manyApts).toMatch(/several apartments/);
    for (const w of [ru, en]) for (const x of [w.manyApts, w.manyAptsLabel, w.manyAptsPlaceholder]) expect(x.trim().length).toBeGreaterThan(3);
    expect(en.manyApts).not.toBe(ru.manyApts);
  });
});
