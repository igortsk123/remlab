import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z94 цикл 2 (директор common 20.12, живые кадры HoZDNqT5): в туре, где только коробки, — 1) нет цены → не рисуем «()» и пустую «Стоимость всего»;
// 2) имя коробки по-русски из словаря страницы («Ванна», «Раковина», «Унитаз»), не код «Bathtub / bathtub»; 3) у каждой коробки в списке подпись
// «подходящего товара пока нет»; 4) ракурс считает вид по-русски (иначе «главной вещи» нет, и кадр уходит в пустой угол). Код берём прямо из страниц.
const html = readFileSync(process.env.KOROBKA_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const obo = readFileSync("tools/etazhi-stranica/pokaz-obolochka.js", "utf8");
const vid = readFileSync("tools/etazhi-stranica/pokaz-vid.js", "utf8");
const cut = (src: string, a: string, b: string) => {
  const i = src.indexOf(a), j = src.indexOf(b);
  if (i < 0 || j < i) throw new Error(`нет блока ${a}`);
  return src.slice(i, j);
};
const boxes = cut(html, "// BOXES START", "// BOXES END");
const nofurn = cut(html, "// NOFURN START", "// NOFURN END");
const tipru = cut(html, "// TIPRU START", "// TIPRU END");   // словарь — внутри CAMFIT: его исполняет и `demo-cams.mjs` (ракурс)
const camfit = cut(html, "// CAMFIT START", "// CAMFIT END");
type Item = { role?: string; strategy?: string; sku?: { name?: string } };
type Api = {
  trTipRu: (r: string) => string; trNameRu: (n: string) => string; trKorobkaNota: (i: Item) => string; isBoxItem: (i: Item) => boolean;
  camRole: (i: Item) => string;
};
const page = (lang: "ru" | "en"): Api =>
  new Function("LANG", "D", "roomIdOf", "trRebuilding", `${tipru};${nofurn};${boxes};const camRole=it=>trTipRu(String(it.role||'').replace(/\\s+\\d+$/,''));return {trTipRu,trNameRu,trKorobkaNota,isBoxItem,camRole};`)(
    lang, { trial: { flags: ["neural_plan_v1"] }, apartment_rooms: [], rooms_geo: {}, variants: [] }, () => "living", () => false) as Api;

// виды трёх туров из живых ответов нейросети: 9084l-oZ и Hqr0D3hd — по-русски, HoZDNqT5 — по-английски
const TURY = {
  "9084l-oZ (русские виды)": ["ванна", "унитаз", "тумба под раковину", "стиральная машина", "кухня-ряд", "холодильник"],
  "Hqr0D3hd (русские виды)": ["кухня-ряд", "холодильник", "унитаз", "ванна", "раковина"],
  "HoZDNqT5 (английские виды)": ["sofa", "table-dining", "chair", "stove", "sink", "bathtub", "basin", "toilet"],
} as const;
const RU = { sofa: "диван", "table-dining": "стол обеденный", chair: "стул", stove: "плита", sink: "мойка", bathtub: "ванна", basin: "раковина", toilet: "унитаз" } as Record<string, string>;
const cap = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

describe("имя коробки — русское название вида, не код", () => {
  for (const [tur, roli] of Object.entries(TURY)) {
    it(`${tur}: имя «Вид · размер» и вид под ним по-русски (RU); в EN имя не трогаем`, () => {
      const ru = page("ru"), en = page("en");
      for (const r of roli) {
        const want = RU[r] || r;
        expect(ru.trTipRu(r)).toBe(want);
        expect(ru.trTipRu(`${r} 2`)).toBe(`${want} 2`);   // с номером места
        expect(ru.trNameRu(`${cap(r)} · 160×70 см`)).toBe(`${cap(want)} · 160×70 см`);
        expect(ru.trNameRu(`${cap(want)} · 160×70 см`)).toBe(`${cap(want)} · 160×70 см`);   // русское — как было
        expect(ru.camRole({ role: `${r} 2` })).toBe(want);   // ракурс видит русский вид
      }
      // английский режим страницы подпись роли переводит сам (`__trText`), здесь имя не меняется
      expect(en.trNameRu).toBeTypeOf("function");
    });
  }
  it("настоящий товар и неизвестный вид не трогаем", () => {
    const p = page("ru");
    expect(p.trNameRu("Диван прямой divan.ru Роттердам-3")).toBe("Диван прямой divan.ru Роттердам-3");
    expect(p.trNameRu("Sofa Rotterdam · 214×98 см")).toBe("Sofa Rotterdam · 214×98 см");   // не вид из словаря — не тронуто
    expect(p.trTipRu("sofa-bed-xyz")).toBe("sofa-bed-xyz");
    expect(p.trTipRu("")).toBe("");
  });
  it("в словаре есть все английские виды HoZDNqT5", () => {
    for (const r of TURY["HoZDNqT5 (английские виды)"]) expect(tipru).toContain(`'${r}':'${RU[r]}'`);
  });
});

describe("ракурс считается по русскому виду — блок CAMFIT исполняется сам по себе (`demo-cams.mjs`)", () => {
  it("camRole и словарь лежат в CAMFIT; блок исполняется без остальной страницы, английский вид → русский", () => {
    expect(camfit).toContain("// TIPRU START");
    const api = new Function("D", `${camfit};return {camRole, camItemH};`)({ apartment_rooms: [], room: { w: 400, d: 300 } }) as { camRole: (i: { role: string }) => string; camItemH: (i: { role: string }) => number };
    expect(api.camRole({ role: "sofa" })).toBe("диван");
    expect(api.camRole({ role: "bathtub 2" })).toBe("ванна");   // номер места камера отбрасывает
    expect(api.camRole({ role: "диван 2" })).toBe("диван");
    expect(api.camItemH({ role: "sofa" })).toBe(api.camItemH({ role: "диван" }));   // высота по роли — та же, что у русского вида
  });
});

describe("у каждой коробки в списке — «подходящего товара пока нет»", () => {
  it("коробка: RU и EN; товар, ковёр-плоскость и пустое — без подписи", () => {
    const ru = page("ru"), en = page("en");
    for (const r of Object.values(TURY).flat()) {
      const box = { role: r, strategy: "opus_box", sku: { name: r } };
      expect(ru.trKorobkaNota(box)).toBe("подходящего товара пока нет");
      expect(en.trKorobkaNota(box)).toBe("no suitable item yet");
    }
    expect(ru.trKorobkaNota({ role: "диван", sku: { name: "Диван X" } })).toBe("");
    expect(ru.trKorobkaNota({ role: "ковёр", strategy: "procedural_plane" })).toBe("");
    expect(ru.trKorobkaNota({})).toBe("");
  });
  it("оболочка получает подпись в данных списка и пишет её под названием", () => {
    expect(vid).toContain("nota: typeof trKorobkaNota === 'function' ? trKorobkaNota(it) : ''");
    expect(vid).toContain("tip: tipRu(rol)");
    expect(obo).toContain("podpisPredmeta(L(x, 'tip'), hideShops() ? '' : x.shop, x.sht, x.nota ? t('netmodeli') : '')");
  });
});

describe("нет цены — скобки и пустая сумма не рисуются", () => {
  const blk = cut(obo, "// CENA START", "// CENA END");
  const api = new Function(`${blk};return {cenaTekst,chipTekst,podpisPredmeta};`)() as {
    cenaTekst: (s: number, f: (v: number) => string) => string; chipTekst: (w: string, n: number, c: string) => string;
    podpisPredmeta: (t: string, s: string, n: number, nota: string) => string;
  };
  const fmtPusto = () => "";               // тур без товаров: `fmtCard` отдаёт пустую строку
  const fmtRub = (v: number) => `${v.toLocaleString("ru-RU")} ₽`;
  it("коробки без цены (HoZDNqT5, 6 штук): «Мебель и отделка · 6» — без «()»", () => {
    expect(api.chipTekst("Мебель и отделка", 6, api.cenaTekst(0, fmtRub))).toBe("⌃ Мебель и отделка · 6");
    expect(api.chipTekst("Мебель и отделка", 6, api.cenaTekst(123, fmtPusto))).toBe("⌃ Мебель и отделка · 6");
    expect(api.chipTekst("Furniture and finishes", 6, "")).not.toContain("()");
  });
  it("с ценой — как было, комнаты без мебели — без «· 0»", () => {
    expect(api.chipTekst("Мебель и отделка", 8, api.cenaTekst(121049, fmtRub))).toMatch(/^⌃ Мебель и отделка · 8 \(121.049 ₽\)$/);
    expect(api.chipTekst("Мебель и отделка", 0, "")).toBe("⌃ Мебель и отделка");
  });
  it("сумма «Стоимость всего» пуста, когда цены нет, — блок прячется (`cena()` пуст)", () => {
    expect(api.cenaTekst(0, fmtRub)).toBe("");
    expect(api.cenaTekst(5, fmtPusto)).toBe("");
    expect(obo).toContain("if (PROD && !cena(sum(all))) return box.replaceChildren();");
    expect(obo).toContain("document.querySelector('.total').hidden = PROD && !cena(sum(all));");
    expect(obo).not.toMatch(/\$\{money\(sum\(items\(r\)\)\)\}\)`\s*:\s*''\)/);   // прежняя строка чипа со скобками убрана
  });
  it("строка предмета: вид · магазин · × N · подпись коробки", () => {
    expect(api.podpisPredmeta("ванна", "", 1, "подходящего товара пока нет")).toBe("ванна · подходящего товара пока нет");
    expect(api.podpisPredmeta("диван", "divan.ru", 2, "")).toBe("диван · divan.ru · × 2");
  });
});
