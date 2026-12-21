import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { chitat, obolochka } from "../../tools/etazhi-stranica/inject-pokaz";
import { tourLinks } from "../../lib/trial/tour-page";
import { obolochkaTura, vidTura } from "../../lib/trial/tour-novyj";

// Страница сотни — «как показ try-pokaz» (владелец TG 7609–7617): карточки листов, «Смотреть в 3D →» — ссылка ПОКУПАТЕЛЯ в новом окне.
// Ключ агента `k` из списка листов на страницу не попадает; оболочка тура и показа — одни файлы.
const host = readFileSync("tools/etazhi-stranica/sotnya-try/index.html", "utf8");
const adres = new Function(`${host.match(/function adres\(l\) \{[^\n]*\}/)![0]}\nreturn adres;`)() as (l: { job: string; k?: string }) => string;
const JOB = "l4ZXhWvMyy1SkfIUAuGL-g", K = "ZW8Z8Ds1bDlzlJbJansYMw";

describe("страница сотни: карточки с ссылкой покупателя, тур — оболочка показа", () => {
  it("адрес карточки — ссылка тура без ключа агента и без опроса `tourLinks(job, null).agent` (`quiz=0`, Z74): ни `quiz=1`, ни служебных параметров старого экрана", () => {
    const a = adres({ job: JOB, k: K });
    expect(a).toBe(tourLinks(JOB, null).agent);
    expect(a).toBe(`/try/${JOB}/tour?quiz=0`);
    expect(a).not.toContain("quiz=1");
    for (const p of ["k=", K, "staryj", "vkladka", "embed", "vid=", "#"]) expect(a).not.toContain(p);
  });
  it("сервер отвечает на этот адрес оболочкой (как покупателю), а не прежним туром-мастером", () => {
    const u = new URL(adres({ job: JOB, k: K }), "https://x.test");
    for (const dest of ["document", "object", null]) expect(vidTura(u.searchParams, dest, "ru").rezhim, String(dest)).toBe("obolochka");
  });
  it("оболочка боевого тура и страница показа собраны из одних файлов (расхождение слоя → красный)", () => {
    const c = chitat();
    expect(obolochkaTura("ru")).toBe(obolochka(c, { lang: "ru" }));   // боевая оболочка (pokaz-sloy.json) = оболочка из файлов показа
    expect(obolochkaTura("en")).toBe(obolochka(c, { lang: "en" }));
  });
  it("вкладки: те же четыре, «Фото» первой и всегда (владелец TG 7439: «где раздел фото?»); тур без фото открывается на «Интерьер» (Z74)", () => {
    const { skript } = chitat();
    const строка = skript.match(/const tabs = \(\) => [^\n]*?;/)![0];
    expect(строка).not.toContain("PROD");
    expect(new Function(`${строка}\nreturn tabs();`)()).toEqual(["foto", "interyer", "plan", "tur"]);
    expect(skript).toContain("(pervyj && S.tab === 'foto' && !fotos().length)) S.tab = 'interyer';");   // у комнаты нет фото — первым открывается «Интерьер»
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
  it("страница сотни не оборачивает тур и не светит служебное: нет рамки, листалки, версии, ключа; кнопка — новое окно", () => {
    for (const s of ["<object", "<iframe", 'id="niz"', "data-podpis", "staryj", "vkladka", "листалка", "готово ", "Правка плана", "Ссылка покупателю", "location.replace", "l.k", "x.k", "encodeURIComponent(l.k)"]) expect(host, s).not.toContain(s);
    expect(host).toContain('a.target = "_blank"');
    expect(host).toContain("Смотреть в 3D →");
    expect(host).toContain('"Лист " + nomer(x.id)');
  });
  it("карточки рисуются из списка: по одной на лист, по порядку id, ключ нигде не выводится", () => {
    const els: { tag: string; textContent: string; href?: string; target?: string; rel?: string; kids: unknown[] }[] = [];
    const mk = (tag: string) => { const e = { tag, textContent: "", kids: [] as unknown[], appendChild(c: unknown) { this.kids.push(c); } }; els.push(e as never); return e; };
    const grid = { hidden: true, cards: [] as { kids: { textContent: string; href?: string; target?: string }[] }[], replaceChildren(...c: never[]) { this.cards = c; } };
    const flags = { hidden: true };
    const nodes: Record<string, unknown> = { zhdi: { hidden: false }, pusto: flags, spisok: grid };
    let tick: (() => void) | null = null;
    const doc = { getElementById: (i: string) => nodes[i], createElement: mk };
    const listy = [{ id: "z47-003", job: "C".repeat(22), k: K }, { id: "z47-001", job: JOB, k: K, plan: "pl/z47-001.jpg?v=ab12cd34", rooms: 3, spaces: 6, m2: 38.5 },
      { id: "z47-002", job: "D".repeat(22), rooms: 1, spaces: 2, m2: 20, staroe: true }];
    const fetchOk = () => Promise.resolve({ ok: true, json: () => Promise.resolve({ listy }) });
    new Function("document", "fetch", "setInterval", host.match(/<script>([\s\S]*)<\/script>/)![1]!)(doc, fetchOk, (f: () => void) => { tick = f; });
    expect(tick).toBeTypeOf("function");
    return Promise.resolve().then(() => Promise.resolve()).then(() => Promise.resolve()).then(() => {
      expect(grid.hidden).toBe(false);
      expect(grid.cards).toHaveLength(3);
      const [a1, , a3] = grid.cards.map((c) => c.kids.find((x) => x.href) as { href: string; target: string }) as [{ href: string; target: string }, unknown, { href: string; target: string }];
      expect(a1.href).toBe(`/try/${JOB}/tour?quiz=0`);
      expect(a3.href).toBe(`/try/${"C".repeat(22)}/tour?quiz=0`);
      expect(a1.target).toBe("_blank");
      const caption = (c: { kids: unknown[] }) => (c.kids as { textContent: string }[]).find((x) => /^Лист /.test(x.textContent))!.textContent;
      expect(grid.cards.map(caption)).toEqual(["Лист 1", "Лист 2", "Лист 3"]);
      expect(JSON.stringify(els)).not.toContain(K);
      // лист 1: картинка плана первой, подпись «комнат · м²»; лист 3 (в списке нет плана и чисел): ни картинки, ни пустой подписи
      const kids = (i: number) => grid.cards[i]!.kids as { tag: string; src?: string; alt?: string; textContent: string }[];
      expect(kids(0).map((x) => x.tag)).toEqual(["img", "figcaption", "p", "a"]);
      expect(kids(0)[0]).toMatchObject({ src: "pl/z47-001.jpg?v=ab12cd34", alt: "План листа 1" });
      expect(kids(0)[2]!.textContent).toBe("38,5 м²\n3 комнаты · 6 помещений");
      expect(kids(2).map((x) => x.tag)).toEqual(["figcaption", "a"]);
      // лист 2: живой тур не прочитан (Z95 п.3) — числа первой сборки + строка «числа — по старой сборке»; у листа 1 (живые числа) такой строки нет
      expect(kids(1).map((x) => x.tag)).toEqual(["figcaption", "p", "p", "a"]);
      expect(kids(1)[2]!.textContent).toBe("числа — по старой сборке");
      expect(JSON.stringify(kids(0))).not.toContain("старой сборке");
    });
  });
  it("подпись плана: «комната / комнаты / комнат» по-русски, дробные м² с запятой", () => {
    const src = host.match(/function slovo\(n, a, b, c\) \{[^\n]*\}\n\s*function podpis\(x\) \{[\s\S]*?\n  \}/)![0];
    const podpis = new Function(`${src}\nreturn podpis;`)() as (x: { rooms?: number; spaces?: number; m2?: number }) => string;
    expect([1, 2, 4, 5, 11, 12, 14, 21, 22].map((n) => podpis({ rooms: n }))).toEqual(
      ["1 комната", "2 комнаты", "4 комнаты", "5 комнат", "11 комнат", "12 комнат", "14 комнат", "21 комната", "22 комнаты"]);
    expect([1, 2, 5, 11, 21].map((n) => podpis({ spaces: n }))).toEqual(["1 помещение", "2 помещения", "5 помещений", "11 помещений", "21 помещение"]);
    expect(podpis({ rooms: 3, spaces: 9, m2: 41.5 })).toBe("41,5 м²\n3 комнаты · 9 помещений");
    expect(podpis({ m2: 30 })).toBe("30 м²");
    expect(podpis({})).toBe("");
  });
});
