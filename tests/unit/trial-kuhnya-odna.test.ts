// На кухне одна мойка и одна плита (T-20261213-kuhnya-dubl): значок гарнитура рисовал их на каждом куске — на листе e007 вышло по две.
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

type Pt = [number, number];
type Item = { type: string; c: Pt; w: number; d: number; kom?: string };
type Shape = [string, Record<string, unknown>];
type Teh = { sink: boolean; hob: boolean };

const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (n: string) => {
  const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return html.slice(a, b);
};
const api = new Function(`${cut("TRICON")}\nreturn {trIconShapes, trKuhTehnika};`)() as {
  trIconShapes: (type: string, w: number, d: number, pal?: unknown, teh?: Teh) => Shape[];
  trKuhTehnika: (items: Item[]) => { teh: Map<Item, Teh>; zhurnal: string[] };
};

/** Сколько плит и моек нарисовано на всех предметах: плита — четыре конфорки, мойка — лишний прямоугольник к корпусу. */
const narisovano = (items: Item[]) => {
  const { teh } = api.trKuhTehnika(items);
  let plit = 0, moek = 0;
  for (const i of items.filter((x) => x.type.startsWith("кухня"))) {
    const s = api.trIconShapes(i.type, i.w, i.d, undefined, teh.get(i));
    plit += s.filter(([t]) => t === "circle").length / 4;
    moek += s.filter(([t]) => t === "rect").length - 1;
  }
  return { plit, moek };
};
const kus = (type: string, x: number, y: number, w: number, kom = "0:kitchen-1"): Item => ({ type, c: [x, y], w, d: 0.6, kom });

// лист e007 (чтение «лист + куски»): ряд 1.65 м вверху, плечо 1.6 м у стены санузла
const ryad = kus("кухня-ряд", 3.27, 0.55, 1.65), plecho = kus("кухня-плечо", 4.4, 1.05, 1.6);
const vanna: Item = { type: "ванна", c: [5.3, 1.5], w: 1.7, d: 0.7, kom: "0:bathroom-1" };

describe("кухня: одна мойка и одна плита", () => {
  it("e007: без счёта по кухне значок даёт по две; со счётом — по одной, мойка на плече у санузла, плита на ряду, строка в журнале", () => {
    const bez = [ryad, plecho].flatMap((i) => api.trIconShapes(i.type, i.w, i.d));
    expect(bez.filter(([t]) => t === "circle")).toHaveLength(8);
    expect(narisovano([ryad, plecho, vanna])).toEqual({ plit: 1, moek: 1 });
    const { teh, zhurnal } = api.trKuhTehnika([ryad, plecho, vanna]);
    expect(teh.get(plecho)).toEqual({ sink: true, hob: false });
    expect(teh.get(ryad)).toEqual({ sink: false, hob: true });
    expect(zhurnal).toEqual(["kitchen 0:kitchen-1: extra sinks removed 1, extra hobs removed 1"]);
  });
  it("название кусков не важно: два «ряда» (так отвечает и v12) — тоже по одной; решает длина куска, а не имя", () => {
    expect(narisovano([kus("кухня-ряд", 1, 1, 2.0), kus("кухня-ряд", 2, 2, 2.4)])).toEqual({ plit: 1, moek: 1 });
    expect(narisovano([kus("кухня-плечо", 1, 1, 2.0), kus("кухня-плечо", 2, 2, 2.4)])).toEqual({ plit: 1, moek: 1 });
    // e007 из v12: 2.0 и 1.2 м — техника помещается только на одном, дубля не было
    expect(narisovano([kus("кухня-ряд", 4.4, 1.2, 2.0), kus("кухня-ряд", 3, 0.5, 1.2)])).toEqual({ plit: 1, moek: 1 });
  });
  it("один длинный кусок — и мойка, и плита на нём, журнал пуст", () => {
    expect(narisovano([ryad, vanna])).toEqual({ plit: 1, moek: 1 });
    expect(api.trKuhTehnika([ryad]).zhurnal).toEqual([]);
  });
  it("три куска П-образной кухни — всё равно по одной; две кухни — по одной в каждой", () => {
    expect(narisovano([ryad, plecho, kus("кухня-плечо", 2, 1.5, 2.4)])).toEqual({ plit: 1, moek: 1 });
    expect(narisovano([ryad, plecho, kus("кухня-ряд", 3, 6, 2.4, "1:kitchen-2"), kus("кухня-плечо", 4, 7, 1.8, "1:kitchen-2")])).toEqual({ plit: 2, moek: 2 });
  });
  it("отдельная раковина в кухне — это и есть мойка; раковина в санузле кухне не мешает", () => {
    const r = (kom: string): Item => ({ type: "раковина", c: [2, 2], w: 0.6, d: 0.45, kom });
    expect(narisovano([ryad, plecho, r("0:kitchen-1")])).toEqual({ plit: 1, moek: 0 });
    expect(narisovano([ryad, plecho, r("0:bathroom-1")])).toEqual({ plit: 1, moek: 1 });
  });
  it("колонна и короткий кусок техники не несут", () => {
    expect(narisovano([kus("кухня-колонна", 1, 1, 1.8), kus("кухня-плечо", 2, 2, 1.2), ryad])).toEqual({ plit: 1, moek: 1 });
  });
  it("нет куска от 1,5 м: плита и мойка рядом на самом длинном, строка в журнале", () => {
    const dlinnyi = kus("кухня-ряд", 1, 1, 1.4), korotkiy = kus("кухня-плечо", 2, 2, 0.8);
    expect(narisovano([dlinnyi, korotkiy])).toEqual({ plit: 1, moek: 1 });
    const { teh, zhurnal } = api.trKuhTehnika([korotkiy, dlinnyi]);
    expect(teh.get(dlinnyi)).toEqual({ sink: true, hob: true });
    expect(teh.get(korotkiy)).toEqual({ sink: false, hob: false });
    expect(zhurnal).toEqual(["kitchen 0:kitchen-1: no run of 1.5 m, on the longest (1.40 m): sink + hob"]);
    // мойка и плита стоят в разных половинах куска, не друг на друге
    const s = api.trIconShapes(dlinnyi.type, dlinnyi.w, dlinnyi.d, undefined, { sink: true, hob: true });
    const moika = s.filter(([x]) => x === "rect")[1]![1] as { x: number; width: number };
    const konforki = s.filter(([x]) => x === "circle").map(([, a]) => a as { cx: number; r: number });
    expect(Math.min(...konforki.map((c) => c.cx - c.r))).toBeGreaterThan(moika.x + moika.width);
  });
  it("не влезают (короче 45 + 60 см) — только мойка", () => {
    expect(narisovano([kus("кухня-ряд", 1, 1, 0.9)])).toEqual({ plit: 0, moek: 1 });
    expect(narisovano([kus("кухня-ряд", 1, 1, 1.05)])).toEqual({ plit: 1, moek: 1 });
    expect(api.trKuhTehnika([kus("кухня-ряд", 1, 1, 0.9)]).zhurnal[0]).toContain("on the longest (0.90 m): sink");
  });
  it("отдельная раковина в кухне и куски короче 1,5 м — дорисовываем только плиту", () => {
    const rakovina: Item = { type: "раковина", c: [2, 2], w: 0.5, d: 0.35, kom: "0:kitchen-1" };
    expect(narisovano([kus("кухня-ряд", 1, 1, 1.4), rakovina])).toEqual({ plit: 1, moek: 0 });
    expect(narisovano([kus("кухня-ряд", 1, 1, 0.8), rakovina])).toEqual({ plit: 1, moek: 0 });
  });
  it("одна колонна или глухой конец без столешницы — ничего не дорисовываем", () => {
    expect(narisovano([kus("кухня-колонна", 1, 1, 0.6), kus("кухня-глухой-конец", 2, 2, 0.9)])).toEqual({ plit: 0, moek: 0 });
  });
  it("страница считает по кухне при рисовании и знает комнату предмета", () => {
    expect(html).toContain("const kuh=trKuhTehnika(items);");
    expect(html).toContain("kuh.teh.get(it)");
    expect(html).toContain("kom:komOf(f.c)");
  });
});
