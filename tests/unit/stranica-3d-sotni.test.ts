import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// СТРАНИЦА 3D СОТНИ = ОКНО КОМНАТЫ /demo + ДВА РЯДА КНОПОК (T-20261210-p-3d-demo; владелец TG 4667/4668/4672, ADR-0550):
// вверху — виды «Фото · Интерьер · Вид сверху · Прогулка», внизу — комнаты; «Открыть окно комнаты» и своих панелей нет.
// Тест гоняет настоящие функции страницы на заглушках.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};
const fn = (name: string) => cut(`function ${name}(`, "\n}\n") + "\n}";
/** Функция в одну строку — целиком своей строкой (`fn` режет по «\n}\n» и для неё захватил бы соседей). */
const line = (name: string) => {
  const m = html.match(new RegExp(`^function ${name}\\(.*$`, "m"));
  if (!m) throw new Error("нет в странице: " + name);
  return m[0];
};
/** Подпись площади комнаты («~» у примерной) — настоящими функциями страницы, а не заглушкой. */
const PLOSHCHADI = ["areaIsApprox", "areaPanelRooms", "areaApprox", "areaTxt"].map(line).join("\n");
const run = <T>(src: string, stubs: Record<string, unknown>): T =>
  new Function(...Object.keys(stubs), src)(...Object.values(stubs)) as T;

describe("кнопка комнаты внизу окна", () => {
  const go = (flat: boolean, id: string) => {
    const log: unknown[][] = [];
    run<void>(`${fn("vwGoRoom")}\nvwGoRoom(${JSON.stringify(id)});`, {
      window: { __vidyKvartiry: { room: (r: string) => log.push(["идём", r]), open: (...a: unknown[]) => log.push(["квартира", ...a]) } },
      vwKvartira: () => flat, allVariants: () => [{ room: "living" }, { room: "kitchen" }], roomIdOf: (v: { room: string }) => v.room,
      vwOpenVariant: (i: number) => log.push(["окно", i]), vwMode: (m: string) => log.push(["режим", m]), vwRoomsUi: () => {},
    });
    return log;
  };
  it("окно этой комнаты; смотрим квартиру целиком — идём туда той же сценой; комната без набора — «Прогулкой»", () => {
    expect(go(false, "kitchen")).toEqual([["окно", 1], ["режим", "walk"]]);
    expect(go(true, "kitchen")).toEqual([["идём", "kitchen"]]);
    expect(go(false, "wardrobe")).toEqual([["квартира", "walk", "wardrobe"]]);
  });
});

describe("полоса комнат", () => {
  const rooms = (odin: boolean, now: string, approx: string[] = []) => {
    const made: { dataset: Record<string, string>; className: string; textContent: string }[] = [];
    const nav = { id: "", textContent: "", clientWidth: 0, scrollLeft: 0, appendChild: (b: (typeof made)[number]) => made.push(b), querySelector: () => null, remove: () => {} };
    run<void>(`${PLOSHCHADI}\n${fn("vwRoomsUi")}\nvwRoomsUi();`, {
      D: { apartment_rooms: approx.map((id) => ({ id, area_approx: true })) },
      vidOdin: () => odin, vwKvartira: () => false, cur: 0, allVariants: () => [{ room: now }], roomIdOf: (v: { room: string }) => v.room, vwGoRoom: () => {},
      homeRooms: () => [{ id: "living", title: "Гостиная", areaM2: 19 }, { id: "kitchen", title: "Кухня", areaM2: null }], homeM2: (a: number) => `${a} м²`,
      window: { __vidyKvartiry: { has: () => true } },
      document: { querySelector: () => ({ appendChild: () => {} }), getElementById: () => null, createElement: (t: string) => (t === "nav" ? nav : { dataset: {}, className: "", textContent: "" }) },
    });
    return made.map((b) => `${b.textContent}${b.className ? "*" : ""}`);
  };
  it("названия с площадью, текущая подсвечена; на /demo и во встройке полосы нет", () => {
    expect(rooms(true, "kitchen")).toEqual(["Гостиная 19 м²", "Кухня*"]);
    expect(rooms(false, "kitchen")).toEqual([]);
  });
  it("примерная площадь подписана «~»", () => {
    expect(rooms(true, "kitchen", ["living"])).toEqual(["Гостиная ~19 м²", "Кухня*"]);
  });
});

describe("страница 3D — без своего", () => {
  it("виды квартиры лежат в сцене окна: своих шапки, панели, комнат и подсказки нет", () => {
    expect(html).toContain("#vkBox.invin #vkTop,#vkBox.invin #vkSide,#vkBox.invin #vkRooms,#vkBox.invin #vkInfo,#vkBox.invin #vkHint{display:none!important}");
    expect(html).toContain("if(inWin||openStyle!=='walk'||!name){");
  });
  it("«Открыть окно комнаты» убрана совсем (TG 4661): ни кнопки, ни стиля, ни надписи", () => {
    const rest = html.replace(/\/\/ «Открыть окно комнаты» убрано[^\n]*/, "");
    expect(rest).not.toContain("Открыть окно комнаты");
    expect(rest).not.toContain("Open the room window");
    expect(rest).not.toContain("vkSW");
  });
  it("имя vwFlat занято прежней проверкой «плоский предмет» — вид квартиры в окне зовётся vwKvartira", () => {
    expect(html.match(/function vwFlat\(/g)?.length).toBe(1);
    expect(html).toContain("function vwKvartira(){");
    expect(html).not.toMatch(/vwFlat\(\)/);
  });
  it("в виде квартиры подсвечен один вид: после смены комнаты «Интерьер» не горит рядом с «Прогулкой»", () => {
    expect(fn("vwModeUi")).toContain("if(vwKvartira())window.__vidyKvartiry.tabs();");
    const tabs = cut("  function tabs(){", "\n  }\n");
    expect(tabs).toContain("b.classList.toggle('on',b.dataset.vk===openStyle)");
  });
  it("живая сцена комнаты не поднимается под видом квартиры (телефон: два видеоконтекста не держим)", () => {
    expect(html).toContain("async function liveShow(){\n  if(vwKvartira()){liveHide(); return;}");
  });
});
