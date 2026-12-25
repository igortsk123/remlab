import { describe, expect, it } from "vitest";
import { MAX_SIZE, QUICK_SIZES, VIDY, VID_LABEL, isVid, parseSize, remainingAfter, unitPrice } from "@/lib/admin/partners-view";
import { slugify } from "@/lib/admin/package";
import { packPrice } from "@/lib/partner-api/limit";

// Окна «Пакет партнёра» / «Добавить партнёра» (T-20261223-lk-dizajn, кадры 8б, 8в): чистые правила, без базы.

describe("пакет партнёра: правила окна", () => {
  it("вид пополнения — только выбор админа: оплачено / тест / компенсация; размер вид не определяет", () => {
    expect([...VIDY]).toEqual(["paid", "test", "comp"]);
    expect(VID_LABEL).toEqual({ paid: "Оплачено по счёту", test: "Тест", comp: "Компенсация по претензии" });
    expect(isVid("paid") && isVid("test") && isVid("comp")).toBe(true);
    for (const bad of [undefined, null, "", "PAID", "платно", 1, {}]) expect(isVid(bad), String(bad)).toBe(false);
  });

  it("остаток после = размер − использовано (кадр: 250 при 3 использованных → 247)", () => {
    expect(remainingAfter(250, 3)).toBe(247);
    expect(remainingAfter(10, 0)).toBe(10);
  });

  it("поле размера: только целое 1…100 000, пробелы в тысячах можно, остальное — отказ", () => {
    expect(parseSize("250")).toBe(250);
    expect(parseSize(" 1 000 ")).toBe(1000);
    expect(parseSize("1\u00a0000")).toBe(1000);
    for (const bad of ["", "0", "-5", "2.5", "1e3", "abc", "10 abc", String(MAX_SIZE + 1), "99999999"]) expect(parseSize(bad), bad).toBeNull();
    expect(parseSize(String(MAX_SIZE))).toBe(MAX_SIZE);
  });

  it("цена в окне совпадает с ценой, которую пишет сервер (лестница КП, один файл)", () => {
    for (const n of [1, 10, 99, 100, 249, 250, 499, 500, 1000, 1999, 2000, 5000, 9999, 10000, 20000, MAX_SIZE]) expect(unitPrice(n), String(n)).toBe(packPrice(n));
    expect(unitPrice(250)).toBe(120);   // кадр 8б: 250 × 120 ₽ = 30 000 ₽
  });

  it("быстрые размеры — как в кадре", () => {
    expect([...QUICK_SIZES]).toEqual([10, 100, 250, 500, 1000, 2000, 5000]);
  });

  it("код партнёра из названия: латиница, цифры и дефис, 2–34 знака, начинается с буквы или цифры", () => {
    expect(slugify("Студия «Лофт»")).toBe("studiya-loft");
    expect(slugify("ЖК «Северный»")).toBe("zhk-severnyy");
    expect(slugify("Мебель-Онлайн")).toBe("mebel-onlayn");
    expect(slugify("Сайт «Квартиры 24»")).toBe("sayt-kvartiry-24");
    expect(slugify("«»")).toBe("partner");
    expect(slugify("«1»")).toBe("partner");   // меньше двух знаков — запасное имя
    const long = slugify("Очень длинное название партнёра из девяноста знаков ".repeat(3));
    expect(long.length).toBeLessThanOrEqual(34);
    expect(long).toMatch(/^[a-z0-9][a-z0-9-]*[a-z0-9]$/);
  });
});
