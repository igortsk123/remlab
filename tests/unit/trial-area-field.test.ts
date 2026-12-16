// Поле «Общая площадь квартиры» на /try (TG 5917): разбор ввода и строка в `listing`; строку должен понимать разбор объявления воркера (listing.py:total_area).
import { describe, expect, it } from "vitest";
import { areaLine, listingText, parseArea } from "@/lib/trial/area-field";

describe("поле «Общая площадь квартиры» (необязательное)", () => {
  it("пусто и пробелы — не ошибка, площади нет", () => {
    expect(parseArea("")).toEqual({ ok: true, m2: null });
    expect(parseArea("   ")).toEqual({ ok: true, m2: null });
    expect(parseArea(null)).toEqual({ ok: true, m2: null });
  });
  it("число: целое, с запятой, с точкой, с «м²» на конце", () => {
    expect(parseArea("45")).toEqual({ ok: true, m2: 45 });
    expect(parseArea(" 45,5 ")).toEqual({ ok: true, m2: 45.5 });
    expect(parseArea("72.25")).toEqual({ ok: true, m2: 72.25 });
    expect(parseArea("54 м²")).toEqual({ ok: true, m2: 54 });
    expect(parseArea("54 m2")).toEqual({ ok: true, m2: 54 });
  });
  it("не число, ноль, минус, слишком много — ошибка (форма просит поправить)", () => {
    for (const bad of ["abc", "0", "-5", "45,555", "4 5", "99999", "45 метров", "1e3"]) expect(parseArea(bad), bad).toEqual({ ok: false });
  });
  it("строка для объявления: RU и EN, без площади — пусто", () => {
    expect(areaLine(45, "ru")).toBe("Общая площадь: 45 м²");
    expect(areaLine(45.5, "ru")).toBe("Общая площадь: 45,5 м²");
    expect(areaLine(45.5, "en")).toBe("Total area: 45.5 m²");
    expect(areaLine(null, "en")).toBe("");
  });
  it("listing: ссылка Этажей из имени файла + площадь, либо одно из них, либо пусто", () => {
    const link = "https://sochi.etagi.com/realty/7564914/";
    expect(listingText(link, 54.3, "ru")).toBe(`${link}\nОбщая площадь: 54,3 м²`);
    expect(listingText(link, null, "ru")).toBe(link);
    expect(listingText("", 60, "en")).toBe("Total area: 60 m²");
    expect(listingText("", null, "ru")).toBe("");
  });
});
