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

describe("страница плана — только 2D (TG 4624–4626)", () => {
  it("карточек комнат нет, «3D →» у комнат нет, подпись о площадях — не над планом", () => {
    expect(html).toContain("\nbody.vid-odin #hmRooms{display:none}\n");
    expect(html).toContain(":go?vidOdin()?null:{t:trIconsOn()?'3D →'");
    expect(html).toContain("if(!vidOdin())box.insertAdjacentHTML('beforeend',areaBanner());");
  });
  const foot = (odin: boolean, lang: string) => {
    const btn: { onclick?: unknown } = {}, f = { id: "", innerHTML: "", querySelector: () => btn, remove: () => {} }, put: unknown[] = [];
    run<void>(`${fn("planFoot")}\nplanFoot();`, {
      vidOdin: () => odin, LANG: lang, areaBanner: () => "<p class=ar-note>~</p>", plan3dOpen: () => {},
      document: { getElementById: () => null, querySelector: () => ({ appendChild: (x: unknown) => put.push(x) }), createElement: () => f },
    });
    return { html: f.innerHTML, n: put.length };
  };
  it("под планом — подпись, потом одна кнопка «Смотреть в 3D» (RU и EN); /demo — без неё", () => {
    expect(foot(true, "ru").html).toBe('<p class=ar-note>~</p><button type="button" id="plan3d">Смотреть в 3D →</button>');
    expect(foot(true, "en").html).toContain(">View in 3D →</button>");
    expect(foot(false, "ru")).toEqual({ html: "", n: 0 });
  });
  const open3d = (can: boolean) => {
    const log: unknown[][] = [];
    run<void>(`${fn("plan3dOpen")}\nplan3dOpen();`, {
      window: { __vidyKvartiry: { can: () => can, open: (...a: unknown[]) => log.push(["квартира", ...a]) } },
      allVariants: () => [{ id: "a" }, { id: "b", room: "r2" }], roomIdOf: (v: { room?: string }) => v.room,
      vwOpenVariant: (i: number) => log.push(["комната", i]), vwMode: (m: string) => log.push(["режим", m]),
    });
    return log;
  };
  it("кнопка — отдельный 3D всей квартиры; сцены нет — окно первой комнаты с обстановкой", () => {
    expect(open3d(true)).toEqual([["квартира", "walk"]]);
    expect(open3d(false)).toEqual([["комната", 1], ["режим", "walk"]]);
  });
  const px = (natural: number, nameEm: number, w: number, h: number) =>
    run<{ name: number; rest: number; show: boolean }>(`${cut("function planLabelPx(", "// PLANTYPO END")}\nreturn planLabelPx(${natural},${nameEm},${w},${h},2);`, {});
  it("подписи одной шкалой: имя 13–16 px, площадь на ступень меньше, не мельче 11; не влезает — только площадь", () => {
    expect(px(20, 5, 300, 200)).toEqual({ name: 16, rest: 14, show: true });
    expect(px(7, 5, 300, 200)).toEqual({ name: 13, rest: 11, show: true });
    expect(px(12, 6, 74, 200)).toEqual({ name: 11.5, rest: 11, show: true });
    expect(px(7, 7, 60, 60)).toEqual({ name: 11, rest: 11, show: false });
  });
  it("плашки о масштабе нет; прежний вид и /demo — как были", () => {
    const st = (odin: boolean) => run<{ st: unknown; more: string[] }>(`${fn("trAccInfo")}\nreturn trAccInfo([]);`, {
      vidOdin: () => odin, TR_EN: () => false, trRoom: () => null, roomApprox: () => false, D: {}, roomOutcome: () => "", outcomeTxt: () => "",
      TRL: {}, trAskSizes: () => false, trKey: () => "", consentTxt: () => "",
      scaleUnconfirmed: () => true, scaleTxt: () => "Масштаб не подтверждён", scaleArea: () => false, scaleAreaTxt: () => "",
    });
    expect(st(true)).toMatchObject({ st: null, more: [] });
    expect(st(false).st).toEqual({ t: "Масштаб не подтверждён" });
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
