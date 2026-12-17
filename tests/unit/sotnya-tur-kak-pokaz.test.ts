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
  it("страница сотни не оборачивает тур: нет рамки, нижней полосы, листалки, подписи версии", () => {
    for (const s of ["<object", "<iframe", 'id="niz"', "data-podpis", "staryj", "vkladka", "листалка", "готово "]) expect(host, s).not.toContain(s);
    expect(host).toContain("location.replace(adres(l))");
  });
});
