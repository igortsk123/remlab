import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import TUR_EKRAN from "@/tools/scout/rules/tur-ekran.json";
import { injectTour } from "@/lib/trial/tour-page";
import { editArea } from "@/lib/trial/areas-approx";

// Экран тура сотни (T-20261209-a4-noch, владелец TG 4244/4417): Н2 нажатие на комнату 2D → «Прогулка» в ней, Н3 название комнаты при входе,
// Н7 площади на 2D («~», правка, подпись), Н1 листалка. Все правила общие (без ID листов), выключатели — `tools/scout/rules/tur-ekran.json`
// (страница получает их как `window.__TOUR_EKRAN`). Чистые функции достаём из `index.html` как есть.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };

describe("выключатели экрана тура", () => {
  it("каждый выключатель — в json с _why и в странице (`__TOUR_EKRAN`)", () => {
    const flags = Object.entries(TUR_EKRAN).filter(([k]) => !k.startsWith("_"));
    expect(flags.length).toBeGreaterThanOrEqual(8);
    for (const [k] of flags) expect(String((TUR_EKRAN as Record<string, unknown>)[`_${k}_why`] ?? "").length, k).toBeGreaterThan(30);
    const page = injectTour("<html><head></head><body></body></html>", "t1t1t1t1t1t1t1t1t1t1t1", 0);
    const m = page.match(/window\.__TOUR_EKRAN=(\{[^;]*\});/);
    expect(m).not.toBeNull();
    const got = JSON.parse(m![1]!);
    for (const [k, v] of flags) expect(got[k], k).toBe(v);
  });
});

describe("Н2/Н3: из 2D — в 3D комнаты, название при входе", () => {
  it("нажатие на комнату плана открывает «Прогулку» в этой комнате (если сцена доступна и правило включено)", () => {
    expect(html).toContain("if(br&&vk&&vk.can&&vk.can()){vk.open('walk',br.id); return;}");
    expect(html).toContain("can:function(){ return !!RU.plan_click_3d&&haveTour(); }");
  });
  it("карточка названия — по правилу `room_card`, гаснет по `room_card_ms`, при смене комнаты показывается заново", () => {
    expect(html).toContain("if(!RU.room_card||openStyle!=='walk'||!name)return;");
    expect(html).toContain("Math.max(800,+RU.room_card_ms||2600)");
    expect(html).toContain("if(openStyle==='walk'){ picked=id; card(id);");
  });
});

describe("Н7: площади на 2D", () => {
  const src = cut("function areaIsApprox(r){", "function areaPanelRooms(){") + cut("function areaRoomsFor(", "function areaPanelRooms(){");
  const L = new Function(`${src}\nreturn {areaIsApprox, areaParse, areaRoomsFor};`)() as Record<string, any>;

  it("примерная — по полю area_approx, запасной путь — метка в flags; явное false (поправлена человеком) важнее метки", () => {
    expect(L.areaIsApprox({ area_approx: true })).toBe(true);
    expect(L.areaIsApprox({ flags: ["area_from_label", "area_approx"] })).toBe(true);
    expect(L.areaIsApprox({ flags: ["area_approx"], area_approx: false })).toBe(false);
    expect(L.areaIsApprox({ flags: ["area_from_label"] })).toBe(false);
    expect(L.areaIsApprox(null)).toBe(false);
  });
  it("ввод площади: запятая и точка, до сотых; ноль, минус, текст и > 500 — отказ", () => {
    expect(L.areaParse("12,5")).toBe(12.5);
    expect(L.areaParse(" 9.126 ")).toBe(9.13);
    for (const bad of ["", "0", "-3", "abc", "501", null]) expect(L.areaParse(bad), String(bad)).toBe(0);
  });
  it("правка одной примерной: она точная («человек»), остальные примерные пересчитаны, точные не тронуты (модуль a5 на данных страницы)", () => {
    const sq = (w: number, d: number) => [[0, 0], [w, 0], [w, d], [0, d]];
    const panel = [
      { id: "a", areaM2: 20, contour: sq(400, 500) },                       // точная, 20 м² по контуру 20 м² (в см²: 200000)
      { id: "b", areaM2: 15, area_approx: true, contour: sq(300, 400) },
      { id: "c", areaM2: 9, flags: ["area_approx"], contour: sq(200, 300) },
    ];
    const rooms = L.areaRoomsFor(panel);
    expect(rooms.map((r: any) => r.area_approx)).toEqual([false, true, true]);
    const res = editArea(rooms, "b", 18);
    expect(res).not.toBeNull();
    const by = Object.fromEntries(res!.rooms.map((r: any) => [r.id, r]));
    expect(by.b.area).toBe(18);
    expect(by.b.area_approx).toBe(false);
    expect(by.b.area_by).toBe("человек");
    expect(by.a.area).toBe(20);                                             // точная — никогда
    expect(by.c.area_approx).toBe(true);
    expect(by.c.area).toBeCloseTo(7.13, 2);                           // k = (20+18) / (контуры точных 200000+120000 см²) → 60000 см² × k
  });
  it("подпись, «~» и правка — под выключателями; текст подписи — слово в слово из плана", () => {
    expect(html).toContain("На плане есть примерные площади — уточните их перед публикацией тура");
    expect(html).toContain("The plan has approximate areas — please refine them before publishing the tour");
    expect(html).toContain("function areaRule(k){ return Object.assign({area_edit:true,area_banner:true}");
    expect(html).toContain("areaLine(br?br.id:r.id,TL.a)");
  });
});
