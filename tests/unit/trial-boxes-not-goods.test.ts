import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Мебель /try по ответу нейросети (T-20261209-04, `tools/scout/opus_mebel_tur.py`, режим 2 `TRIAL_ETAZHI_FURNISH=2`): предмет без подходящего товара —
// серая коробка (`strategy: opus_box`). Правило директора: коробка НЕ товар — в «N товаров», список и сумму не входит, число — подписью «+ K коробок».
// Одно правило на карточку комнаты, окно варианта и чип (`countText`), один признак (`isBoxItem`) на все отборы (корзина, «на вынос», `productsOf`).
type Item = { role: string; strategy?: string; sku?: { name?: string } };
type Api = { isBoxItem: (i: Item | null) => boolean; variantBoxes: (v: { items: Item[] }) => number; boxesWord: (k: number) => string; countText: (n: number, v: { items: Item[] }, w: string) => string };
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("// BOXES START"), b = html.indexOf("// BOXES END", a);
if (a < 0 || b < a) throw new Error("нет блока BOXES");
const block = html.slice(a, b);
const page = (lang: "ru" | "en" = "ru") =>
  new Function("LANG", "variantItems", `${block};return {isBoxItem,variantBoxes,boxesWord,countText};`)(lang, (v: { items: Item[] }) => v.items) as Api;

const mkItem = (strategy?: string): Item => ({ role: "диван", sku: { name: "Диван" }, ...(strategy ? { strategy } : {}) });

describe("серая коробка не товар", () => {
  it("признак — только strategy opus_box (товар, ковёр с товаром, пустое — не коробка)", () => {
    const p = page();
    expect(p.isBoxItem(mkItem("opus_box"))).toBe(true);
    expect(p.isBoxItem(mkItem())).toBe(false);
    expect(p.isBoxItem(mkItem("other"))).toBe(false);
    expect(p.isBoxItem(null)).toBe(false);
  });

  it("подпись: товары и коробки; только коробки; коробок нет — как было", () => {
    const p = page();
    expect(p.countText(5, { items: [mkItem(), mkItem("opus_box"), mkItem("opus_box")] }, "товаров")).toBe("5 товаров + 2 коробки");
    expect(p.countText(0, { items: [mkItem("opus_box")] }, "товаров")).toBe("1 коробка");
    expect(p.countText(3, { items: [mkItem(), mkItem()] }, "товара")).toBe("3 товара");
    expect(p.countText(0, { items: [] }, "товаров")).toBe("0 товаров");
  });

  it("склонение RU и EN", () => {
    const ru = page().boxesWord, en = page("en").boxesWord;
    expect([1, 2, 4, 5, 11, 12, 21, 22, 25].map(ru)).toEqual(["1 коробка", "2 коробки", "4 коробки", "5 коробок", "11 коробок", "12 коробок", "21 коробка", "22 коробки", "25 коробок"]);
    expect([1, 2, 5].map(en)).toEqual(["1 box", "2 boxes", "5 boxes"]);
    expect(page("en").countText(4, { items: [mkItem("opus_box")] }, "items")).toBe("4 items + 1 box");
  });

  it("все четыре отбора товаров исключают коробку (корзина, итог, «на вынос», productsOf)", () => {
    expect(html.match(/filter\(i=>i\.sku&&i\.sku\.name&&!isBoxItem\(i\)\)/g)?.length).toBe(3);
    expect(html).toContain("filter(i=>(i.sku||{}).name&&!isBoxItem(i))");
    expect(html).not.toContain("items.filter(i=>i.sku&&i.sku.name);");    // голого отбора без коробки не осталось
  });

  it("числа окна, карточки и чипа идут через countText", () => {
    expect(html).toContain("<span>${countText(n,v,word)}</span>");
    expect(html).toContain("countText(c.n,c.v,plural(c.n))");
    expect(html).toContain("boxesWord(k)");
  });
});
