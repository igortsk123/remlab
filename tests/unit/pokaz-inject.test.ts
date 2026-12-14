import { describe, expect, it } from "vitest";
import { chitat, obolochka, vstavitVid } from "../../tools/etazhi-stranica/inject-pokaz";

const c = chitat();
const slovar = JSON.parse(c.i18n) as Record<"ru" | "en", Record<string, string>>;

describe("слой показа /try", () => {
  it("подписи есть на обоих языках, в английских нет русских букв", () => {
    expect(Object.keys(slovar.en).sort()).toEqual(Object.keys(slovar.ru).sort());
    for (const [k, v] of Object.entries(slovar.en)) expect(v, k).not.toMatch(/[А-Яа-яЁё]/);
  });

  it("каждая подпись, которую просит скрипт, есть в словаре", () => {
    const nuzhny = [...c.skript.matchAll(/\bt\('(\w+)'\)/g)].map((m) => m[1]!);
    expect(nuzhny.length).toBeGreaterThan(10);
    for (const k of [...nuzhny, "foto", "interyer", "plan", "tur", "items", "fin", "pol", "steny"]) expect(slovar.ru, k).toHaveProperty(k);
  });

  it("оболочка: каждый элемент, который ищет скрипт, есть в разметке; сам скрипт разбирается", () => {
    const html = obolochka(c);
    for (const [, id] of c.skript.matchAll(/\$\('([\w-]+)'\)/g)) expect(html, id).toContain(`id="${id}"`);
    expect(() => new Function(c.skript)).not.toThrow();
    expect(() => new Function(c.vid)).not.toThrow();
    expect(html.split("</script>").length - 1).toBe(2);
  });

  it("переходник вставляется один раз и при повторе заменяется", () => {
    const tour = "<html><body><p>тур</p></body></html>";
    const raz = vstavitVid(tour, c);
    expect(raz).toContain("pokaz-vid");
    expect(vstavitVid(raz, c)).toBe(raz);
    expect(() => vstavitVid("<html></html>", c)).toThrow();
  });
});
