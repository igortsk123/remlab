import { describe, expect, it } from "vitest";
import { checkBuyer, cleanBuyerName, digits, innValid } from "@/lib/lk/buyer";

describe("ИНН покупателя для счёта", () => {
  it("настоящие номера проходят: 10 цифр (организация) и 12 (ИП)", () => {
    expect(innValid("7707083893")).toBe(true);
    expect(innValid("420221376189")).toBe(true);
  });

  it("опечатка в любой цифре, не та длина, буквы — отказ", () => {
    expect(innValid("7707083894")).toBe(false);
    expect(innValid("420221376180")).toBe(false);
    expect(innValid("420221376199")).toBe(false);
    for (const bad of ["", "123", "77070838931", "770708389", "77070838ab", "4202213761890"]) expect(innValid(bad), bad).toBe(false);
  });

  it("пробелы и неразрывные пробелы в номере не мешают; не строка — пусто", () => {
    expect(digits(" 7707 083\u00a0893 ")).toBe("7707083893");
    expect(digits(7707083893)).toBe("");
    expect(digits(null)).toBe("");
  });
});

describe("название покупателя", () => {
  it("лишние пробелы схлопываются; короче 2 и длиннее 150 знаков, управляющие знаки, угловые скобки — отказ", () => {
    expect(cleanBuyerName("  ИП   Иванов  Иван ")).toBe("ИП Иванов Иван");
    expect(cleanBuyerName("А")).toBeNull();
    expect(cleanBuyerName("ё".repeat(151))).toBeNull();
    expect(cleanBuyerName("ё".repeat(150))).not.toBeNull();
    for (const bad of ["ООО «Н36» 😀", "😀😀", "ИП Иванов \u{1F468}\u200d\u{1F4BB}", "ООО ❤️ Ромашка"]) expect(cleanBuyerName(bad), bad).toBeNull();   // Z177-n36: шрифт счёта эмодзи не рисует
    expect(cleanBuyerName("ООО «Ёлка-2» (№ 5), ИП О'Нил — №1")).not.toBeNull();   // обычные знаки названия проходят
    expect(cleanBuyerName("ООО \u0007Ромашка")).toBeNull();
    expect(cleanBuyerName("ООО <b>Ромашка</b>")).toBeNull();
    expect(cleanBuyerName(null)).toBeNull();
    expect(cleanBuyerName(42)).toBeNull();
  });
});

describe("покупатель целиком", () => {
  it("ИП без КПП; организация с КПП из 9 цифр — принимаются, цифры очищаются", () => {
    expect(checkBuyer({ name: "ИП Шубина Ю. А.", inn: "420221376189", kpp: "" })).toEqual({ ok: true, buyer: { name: "ИП Шубина Ю. А.", inn: "420221376189", kpp: "" } });
    expect(checkBuyer({ name: "ООО «Ромашка»", inn: "7707 083 893", kpp: "770701001" })).toMatchObject({ ok: true, buyer: { inn: "7707083893", kpp: "770701001" } });
    expect(checkBuyer({ name: "ООО «Ромашка»", inn: "7707083893" })).toMatchObject({ ok: true });
  });

  it("первая ошибка — по порядку полей на экране: название, ИНН, КПП", () => {
    expect(checkBuyer({ name: "", inn: "1", kpp: "1" })).toEqual({ ok: false, error: "bad_name" });
    expect(checkBuyer({ name: "ООО Ромашка", inn: "1", kpp: "1" })).toEqual({ ok: false, error: "bad_inn" });
    expect(checkBuyer({ name: "ООО Ромашка", inn: "7707083893", kpp: "123" })).toEqual({ ok: false, error: "bad_kpp" });
  });

  it("КПП бывает только у организации: у ИП (12 цифр) с КПП — отказ; пустой вход — отказ", () => {
    expect(checkBuyer({ name: "ИП Шубина", inn: "420221376189", kpp: "770701001" })).toEqual({ ok: false, error: "bad_kpp" });
    expect(checkBuyer(null)).toEqual({ ok: false, error: "bad_name" });
    expect(checkBuyer(undefined)).toEqual({ ok: false, error: "bad_name" });
  });
});
