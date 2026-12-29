import { describe, expect, it } from "vitest";
import { payBlocker } from "@/components/lk/NachisleniyaDialogs";

// Z177-n54: окно «Оплата пришла» — под бледной кнопкой слова, чего не хватает (находка a6 Д-3).
describe("payBlocker", () => {
  it("нет счёта → выберите счёт; нет даты → дата; нет № платёжки (пустой или пробелы) → № платёжки", () => {
    expect(payBlocker(false, "481", "2026-12-29")).toMatch(/Выберите счёт/);
    expect(payBlocker(true, "481", "")).toMatch(/дату оплаты/);
    expect(payBlocker(true, "", "2026-12-29")).toMatch(/№ платёжки/);
    expect(payBlocker(true, "   ", "2026-12-29")).toMatch(/№ платёжки/);
  });
  it("всё заполнено — подсказки нет", () => {
    expect(payBlocker(true, "481", "2026-12-29")).toBeNull();
  });
  it("совпадает с условием неактивной кнопки: подсказка есть ровно тогда, когда кнопка выключена", () => {
    for (const has of [true, false]) for (const no of ["", " ", "7"]) for (const d of ["", "2026-12-29"]) {
      const disabled = !has || no.trim() === "" || d === "";
      expect(payBlocker(has, no, d) !== null, `${has}/${no}/${d}`).toBe(disabled);
    }
  });
});
