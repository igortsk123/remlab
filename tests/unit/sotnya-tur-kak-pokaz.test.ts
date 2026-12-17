import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { chitat, obolochka } from "../../tools/etazhi-stranica/inject-pokaz";
import { tourHref } from "../../lib/trial/i18n";
import { obolochkaTura, vidTura } from "../../lib/trial/tour-novyj";

// Тур со страницы сотни — «ссылка для клиента, 1 в 1 как try-pokaz ВСЕГДА» (владелец TG 7436–7441):
// страница сотни не своя копия тура, а переход на тот же адрес тура, который получает клиент; оболочка тура и показа — одни файлы.
const host = readFileSync("tools/etazhi-stranica/sotnya-try/index.html", "utf8");
const adres = new Function(`${host.match(/function adres\(l\) \{[^\n]*\}/)![0]}\nreturn adres;`)() as (l: { job: string; k: string }) => string;
const JOB = "l4ZXhWvMyy1SkfIUAuGL-g", K = "ZW8Z8Ds1bDlzlJbJansYMw";

describe("тур листа сотни = тур клиента = оболочка показа", () => {
  it("адрес листа — ровно `tourHref` (одна ссылка с /try), без служебных параметров вида старого экрана", () => {
    const a = adres({ job: JOB, k: K });
    expect(a).toBe(tourHref(JOB, "ru", K));
    for (const p of ["staryj", "vkladka", "embed", "vid="]) expect(a).not.toContain(p);
    expect(a).not.toContain("#");
  });
  it("сервер отвечает на этот адрес оболочкой (как человеку), а не прежним туром-мастером", () => {
    const u = new URL(adres({ job: JOB, k: K }), "https://x.test");
    for (const dest of ["document", "object", null]) expect(vidTura(u.searchParams, dest, "ru").rezhim, String(dest)).toBe("obolochka");
  });
  it("оболочка боевого тура и страница показа собраны из одних файлов (расхождение слоя → красный)", () => {
    const c = chitat();
    expect(obolochkaTura("ru")).toBe(obolochka(c, { lang: "ru" }));   // боевая оболочка (pokaz-sloy.json) = оболочка из файлов показа
    expect(obolochkaTura("en")).toBe(obolochka(c, { lang: "en" }));
  });
  it("вкладки: те же четыре, «Фото» первой, и в боевом туре без фото (владелец TG 7439: «где раздел фото?»)", () => {
    const { skript } = chitat();
    const строка = skript.match(/const tabs = \(\) => [^\n]*?;/)![0];
    expect(строка).not.toContain("PROD");
    expect(new Function(`${строка}\nreturn tabs();`)()).toEqual(["foto", "interyer", "plan", "tur"]);
    // пустое «Фото» — тот же текст, что у показа: общий `fotoTekst` + «готовится» от страницы тура
    expect(skript).toContain("const fotoTekst = ");
    expect(skript).toContain("fotogotovitsya");
  });
  it("карточка товара: один `itemRow` на показ и боевой тур — фото (битое = «нет фото»), цвет-кружки, «Заменить в интерьере», «В магазин»", () => {
    const { skript, vid } = chitat();
    const a = skript.indexOf("function itemRow("), kod = skript.slice(a, skript.indexOf("\n}\n", a) + 3);
    for (const s of ["swatches(x)", "otkrytPodbor(x)", "t('swap')", "t('shop')", "onerror:", "class: 'bez'"]) expect(kod, s).toContain(s);
    expect(skript.match(/function itemRow\(/g)).toHaveLength(1);
    // боевой тур отдаёт колонке всё, что itemRow читает: `podbor` (кнопка «Заменить») и `cveta` (кружки)
    const b = vid.indexOf("function predmetyIz("), tur = vid.slice(b, vid.indexOf("\n  }\n", b));
    expect(tur).toContain("podbor:");
    expect(tur).toContain("cveta: cvetaIz(");
  });
  it("кружки цвета тура — товары ленты той же семьи с фото, по ленте своей комнаты; один цвет — один кружок, как у показа; нет ленты — нет кружков", () => {
    const { vid } = chitat();
    const a = vid.indexOf("function cvetaIz("), kod = vid.slice(a, vid.indexOf("\n  }\n", a) + 5);
    const famKey = (p: { fam?: string; msid?: string; name?: string }) => p.fam || p.msid || p.name, look3d = (p: { msid?: string; tint?: number[] }) => `${p.msid || ""}|${(p.tint || []).join(",")}`;
    const run = new Function("famKey", "look3d", "colourName", "toCard", "document", "URL", `${kod}\nreturn cvetaIz;`)(
      famKey, look3d, (fam: { name: string }[], k: number) => fam[k]?.name.split(" ").pop(), (n: number) => n, { baseURI: "https://x.test/try/j/tour" }, URL,
    ) as (s: unknown, feed: unknown) => { hex: string | null; name: string; msid: string; img: string; price: number }[] | null;
    const sofa = { name: "Диван Викс Серый", msid: "a", fam: "viks", img: "img/a.jpg", swatch: "#86858e", price: 25990 };
    const feed = [sofa, { name: "Диван Викс Синий", msid: "b", fam: "viks", img: "img/b.jpg", swatch: "#335", price: 25990 }, { name: "Диван Другой", msid: "c", fam: "other", img: "img/c.jpg" },
      { name: "Диван Викс Без фото", msid: "d", fam: "viks" }, { name: "Диван Викс Серый копия", msid: "a", fam: "viks", img: "img/a2.jpg" }];
    const r = run(sofa, feed)!;
    expect(r.map((c) => c.msid)).toEqual(["a", "b"]);
    expect(r[0]).toMatchObject({ hex: "#86858e", name: "Серый", img: "https://x.test/try/j/img/a.jpg", price: 25990 });
    expect(run(sofa, [sofa])!.map((c) => c.msid)).toEqual(["a"]);   // один цвет — один кружок, как у показа
    expect(run({ ...sofa, msid: "z" }, [{ name: "Другой", msid: "q", img: "img/q.jpg" }])!.map((c) => c.msid)).toEqual(["z"]);
    expect(run({ ...sofa, swatch: undefined, msid: "z" }, [])).toBeNull();      // цвета по фото нет — пустой серый кружок не рисуем
    expect(run(sofa, null)).toBeNull();
    expect(run({ name: "Ковёр без ленты" }, [])).toBeNull();
  });
  it("страница сотни не оборачивает тур: нет рамки, нижней полосы, листалки, подписи версии", () => {
    for (const s of ["<object", "<iframe", 'id="niz"', "data-podpis", "staryj", "vkladka", "листалка", "готово "]) expect(host, s).not.toContain(s);
    expect(host).toContain("location.replace(adres(l))");
  });
});
