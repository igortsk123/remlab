import { readFileSync } from "node:fs";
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

  it("прямая ссылка на старый тур ведёт в новый дизайн; внутри оболочки и со служебными параметрами — нет", () => {
    const kod = vstavitVid("<html><head></head><body></body></html>", c).match(/<!--pokaz-g--><script>([\s\S]*?)<\/script>/)![1]!;
    const kuda = (adres: string, vRamke = false): string => {
      let ushli = "";
      const u = new URL(adres);
      const win: { parent?: unknown } = {};
      win.parent = vRamke ? {} : win;
      new Function("window", "location", kod)(win, { search: u.search, href: u.href, replace: (x: string) => (ushli = x) });
      return ushli;
    };
    const t = "https://x.test/test/try-pokaz/t/?p=e089-e55ec1fa";
    expect(kuda(t)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat");
    expect(kuda(`${t}&lang=en`)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat&lang=en");
    expect(kuda(t, true)).toBe("");
    expect(kuda(`${t}&embed=1`)).toBe("");
    expect(kuda(`${t}&staryj=1`)).toBe("");
  });

  it("боевой тур: «Перейти к планировке» не открывает старую вкладку внутри рамки, а уводит оболочку на «План»", () => {
    let nazhali: ((e: unknown) => void) | undefined;
    const poslano: unknown[] = [];
    const doc = { documentElement: { classList: { add: () => {} } }, addEventListener: (t: string, f: (e: unknown) => void) => { if (t === "click") nazhali ??= f; } };
    const win = { __POKAZ: { q: "lang=ru" }, parent: { postMessage: (m: unknown) => poslano.push(m) } };
    try { new Function("window", "document", "location", "addEventListener", "setInterval", c.vid)(win, doc, { origin: "x", search: "" }, () => {}, () => 0); } catch { /* дальше скрипту нужна вся страница */ }
    let ostanovil = 0;
    const knopka = (est: boolean) => ({ target: { closest: () => (est ? {} : null) }, preventDefault: () => {}, stopPropagation: () => { ostanovil += 1; } });
    nazhali!(knopka(false));
    expect(poslano).toEqual([]);
    nazhali!(knopka(true));
    expect(poslano).toEqual([{ type: "staryj", plan: true }]);
    expect(ostanovil).toBe(1);
  });

  it("переходник вставляется один раз и при повторе заменяется", () => {
    const tour = "<html><head></head><body><p>тур</p></body></html>";
    const raz = vstavitVid(tour, c);
    expect(raz).toContain("pokaz-vid");
    expect(vstavitVid(raz, c)).toBe(raz);
    expect(() => vstavitVid("<html></html>", c)).toThrow();
  });
});
