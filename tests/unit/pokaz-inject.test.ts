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
    expect(kuda(`${t}&lang=ru`)).toBe("https://x.test/test/try-pokaz/?ekran=rezultat&lang=ru");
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

  it("боевой тур на EN: тип товара в колонке переведён; выделение предмета оболочка узнаёт и при появлении, и при снятии", () => {
    type Soob = { type: string; open?: boolean; d?: { komnaty: { predmety: unknown[] }[] } };
    const poslano: Soob[] = [];
    let tik: (() => void) | undefined;
    const variant = { items: [{ role: "кровать 1", sku: { msid: "1", name: "Bed", price: 100 } }] };
    const doc = { documentElement: { classList: { add: () => {} } }, addEventListener: () => {}, getElementById: (id: string) => (id === "shot" ? { classList: { contains: () => true } } : null), querySelector: () => null, baseURI: "http://x/" };
    const win = { __POKAZ: { q: "lang=en" }, parent: { postMessage: (m: Soob) => poslano.push(m) }, __trText: (t: string) => (t === "кровать" ? "bed" : ""),
      __vidyKvartiry: { has: () => true, state: () => ({ open: false }), close: () => {}, open: () => {} } };
    const stranica = { window: win, document: doc, location: { origin: "x", search: "" }, addEventListener: () => {}, setInterval: (f: () => void) => (tik = f), requestAnimationFrame: () => 0, LANG: "en",
      allVariants: () => [variant], roomIdOf: () => "bedroom-1", vwOpenVariant: () => {}, vwMode: () => {}, vwItemAt: () => null, D: { apartment_rooms: [{ id: "bedroom-1", kind: "bedroom", titleEn: "Bedroom" }] },
      items: [], cur: -1, baseRole: (r: string) => r.replace(/\s+\d+$/, ""), itemName: (s: { name: string }) => s.name, toCard: (n: number) => n, VW: { sel: null as number | null } };
    new Function(...Object.keys(stranica), c.vid)(...Object.values(stranica));
    tik!();
    const dannye = poslano.find((m) => m.type === "dannye")!.d!;
    expect(dannye.komnaty[0]!.predmety[0]).toMatchObject({ tip: "кровать", tip_en: "bed" });
    stranica.VW.sel = 0; tik!();
    stranica.VW.sel = null; tik!();
    expect(poslano.filter((m) => m.type === "vydelen").map((m) => m.open)).toEqual([true, false]);
    for (const sel of [".pokaz-vid #vOtherTop", ".pokaz-vid .tr-src2 > .s"]) expect(c.vidCss, sel).toContain(sel);
  });

  it("ссылка покупателя: площадь и название на чертеже не правятся; агенту с ключом — как было (TG 3410)", () => {
    const zapusk = (search: string) => {
      const prav = () => "правка";
      const win = { __POKAZ: { q: "lang=ru" }, parent: { postMessage: () => {} }, areaEdit: prav, areaBind: prav,
        areaLine: () => ({ t: "~12 м² ✎", a: { fill: "#B4531C", "data-area": "living-1", role: "button", tabindex: "0", style: "cursor:pointer" } }) };
      const stranica = { window: win, document: { documentElement: { classList: { add: () => {} } }, addEventListener: () => {} }, location: { origin: "x", search },
        addEventListener: () => {}, setInterval: () => 0, requestAnimationFrame: () => 0 };
      new Function(...Object.keys(stranica), c.vid)(...Object.values(stranica));
      return win;
    };
    const pokupatel = zapusk("?quiz=1");
    expect(pokupatel.areaLine()).toEqual({ t: "~12 м²", a: { fill: "#B4531C", "text-decoration": "none" } });
    expect([pokupatel.areaBind(), pokupatel.areaEdit()]).toEqual([undefined, undefined]);
    const agent = zapusk(`?k=${"a".repeat(22)}`);
    expect([agent.areaLine().t, agent.areaBind(), agent.areaEdit()]).toEqual(["~12 м² ✎", "правка", "правка"]);
  });

  it("боевой тур: комната без 3D подписана понятно, цена есть в карточке предмета и без ценников (телефон)", () => {
    const ceny: number[] = [];
    const win = { __POKAZ: { q: "lang=ru" }, parent: { postMessage: () => {} },
      outcomeTxt: (id: string) => (id === "living-1" ? "не разобрана" : "нет входа"),
      vwRotPlace: (...a: unknown[]) => { ceny.push(a[7] as number); return null; } };
    const stranica = { window: win, document: { documentElement: { classList: { add: () => {} } }, addEventListener: () => {} }, location: { origin: "x", search: "" },
      addEventListener: () => {}, setInterval: () => 0, requestAnimationFrame: () => 0, LANG: "ru", unreadShort: () => "не разобрана", unreadTxt: () => "Не удалось разобрать эту комнату на плане",
      vwItemAt: () => ({}), skuOf: () => ({ price: 17990 }), VW: { sel: 0 } };
    new Function(...Object.keys(stranica), c.vid)(...Object.values(stranica));
    expect(win.outcomeTxt("living-1")).toBe("в 3D без мебели");
    expect(win.outcomeTxt("hall-1")).toBe("нет входа");
    win.vwRotPlace(null, null, 4, [], [], null, null, 0);
    win.vwRotPlace(null, null, 4, [], [], null, null, 5);
    expect(ceny).toEqual([17990, 5]);
  });

  it("переходник вставляется один раз и при повторе заменяется", () => {
    const tour = "<html><head></head><body><p>тур</p></body></html>";
    const raz = vstavitVid(tour, c);
    expect(raz).toContain("pokaz-vid");
    expect(vstavitVid(raz, c)).toBe(raz);
    expect(() => vstavitVid("<html></html>", c)).toThrow();
  });
});
