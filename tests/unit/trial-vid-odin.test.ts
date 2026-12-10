import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// ТУР ОДНИМ ЭКРАНОМ (T-20261210-a5; владелец TG 4505/4507): в туре планировки нет рядов «Интерьер / План квартиры / Вид сверху /
// Прогулка» на странице, комната по умолчанию не выбрана, клик по комнате — окно с одним рядом «Фото · Интерьер · Вид сверху ·
// Прогулка». `/demo` и встройка — как были. Тест гоняет настоящие функции страницы на заглушках.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};
const fn = (name: string) => cut(`function ${name}(`, "\n}\n") + "\n}";
const odinSrc = cut("const vidOdin=", "\n");
const run = <T>(src: string, stubs: Record<string, unknown>): T =>
  new Function(...Object.keys(stubs), src)(...Object.values(stubs)) as T;

describe("выключатель вида", () => {
  const odin = (trial: boolean, win: Record<string, unknown>) => run<boolean>(`${odinSrc}\nreturn vidOdin();`, { TRIAL: () => trial, window: win });
  it("тур планировки — да (по умолчанию); /demo, встройка и выключенный выключатель — нет", () => {
    expect(odin(true, {})).toBe(true);
    expect(odin(false, {})).toBe(false);
    expect(odin(true, { __EMBED: 1 })).toBe(false);
    expect(odin(true, { __TOUR_EKRAN: { vid_odin_ekran: false } })).toBe(false);
    const rules = JSON.parse(readFileSync("tools/scout/rules/tur-ekran.json", "utf8")) as Record<string, unknown>;
    expect(rules.vid_odin_ekran).toBe(true);
  });
});

describe("адрес: комната по умолчанию не выбрана", () => {
  const hash = (which: string, open: boolean) => run<string>(`${fn("hashFor")}\nreturn hashFor(${JSON.stringify(which)});`, {
    vidOdin: () => true, curVid: () => "opus-living",
    document: { getElementById: () => ({ classList: { contains: () => open } }) },
  });
  it("окно закрыто — без «#v=»; открыто — ссылка на комнату; избранное — как было", () => {
    expect(hash("room", false)).toBe("#plan");
    expect(hash("plan", false)).toBe("#plan");
    expect(hash("plan", true)).toBe("#v=opus-living");
    expect(hash("fav", false)).toBe("#fav");
  });
});

describe("ряд режимов окна комнаты", () => {
  const row = (odin: boolean, EN: boolean) => run<string>(`${fn("vwModesHtml")}\nreturn vwModesHtml(${EN});`, {
    vidOdin: () => odin, VW: { mode: "walk" }, window: { __vidyKvartiry: { has: () => true } },
  });
  const labels = (h: string) => [...h.matchAll(/>([^<>]+)<\/button>/g)].map((m) => m[1]);
  it("тур: «Фото · Интерьер · Вид сверху · Прогулка», по-английски — тоже; «Интерьер» — прежний 3D", () => {
    expect(labels(row(true, false))).toEqual(["Фото", "Интерьер", "Вид сверху", "Прогулка"]);
    expect(labels(row(true, true))).toEqual(["Photo", "Interior", "Top view", "Walk"]);
    expect(row(true, false)).toContain('data-vm="walk" class="on">Интерьер');
    expect(row(true, false)).toContain('data-vk="axon"');
    expect(row(true, false)).toContain('data-vk="walk"');
  });
  it("/demo: как было — «Фото | 3D», без видов квартиры", () => {
    expect(labels(row(false, false))).toEqual(["Фото", "3D"]);
    expect(row(false, false)).not.toContain("data-vk");
  });
});

describe("нижняя полоса «Выбрано» на странице плана", () => {
  const bot = (odin: boolean, trial: boolean) => {
    const el = { hidden: false }, cls = new Map<string, boolean>();
    run<void>(`${fn("homeBotShow")}\nhomeBotShow();`, {
      D: {}, vidOdin: () => odin, TRIAL: () => trial, curScreen: () => "plan", certCard: () => ({}), certStick: () => {},
      document: { getElementById: () => el, body: { classList: { toggle: (c: string, on: boolean) => cls.set(c, on) } } },
    });
    return { hidden: el.hidden, pad: cls.get("hm-bot-on") };
  };
  it("тур одним экраном — полосы нет и отступа под неё нет; /demo и прежний тур — как были", () => {
    expect(bot(true, true)).toEqual({ hidden: true, pad: false });
    expect(bot(false, false)).toEqual({ hidden: false, pad: true });
    expect(bot(false, true)).toEqual({ hidden: false, pad: true });
  });
});

describe("подпись «пока без модели»", () => {
  const src = cut("const trNoModelNote=", "\n");
  const note = (noMsid: boolean, strategy?: string) => run<boolean>(`${src}\nreturn trNoModelNote(${noMsid},${JSON.stringify({ strategy })});`, {});
  it("коробка без модели — да; ковёр, картина, зеркало (плоскость с фото) — нет; товар с моделью — нет", () => {
    expect(note(true, "opus_box")).toBe(true);
    expect(note(true)).toBe(true);
    expect(note(true, "procedural_plane")).toBe(false);
    expect(note(false, "opus_box")).toBe(false);
  });
  it("оба списка (окно комнаты и «Прогулка») берут одно правило", () => {
    expect(html.match(/trNoModelNote\(box/g)).toHaveLength(2);
    expect(html.match(/пока без модели':/g)).toHaveLength(1);
  });
});

describe("цена у плоскостей с фото", () => {
  const src = cut("const trFlatGoods=", "\n");
  const goods = (strategy: string, price: number | null) =>
    run<boolean>(`${src}\nreturn trFlatGoods(${JSON.stringify({ strategy })},${JSON.stringify({ price })});`, {});
  it("ковёр с ценой — товар; зеркало без цены и коробка — нет", () => {
    expect(goods("procedural_plane", 7690)).toBe(true);
    expect(goods("procedural_plane", null)).toBe(false);
    expect(goods("procedural_plane", 0)).toBe(false);
    expect(goods("opus_box", 7690)).toBe(false);
  });
  it("оба списка берут одно правило; точка перед «В магазин» — только после «Заменить»", () => {
    expect(html.match(/trFlatGoods\(own,a\)/g)).toHaveLength(3);
    expect(html).toContain("own.strategy!=='ceiling_over'&&!box?' · ':''");
  });
});
