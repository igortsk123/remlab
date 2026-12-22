import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// «Загрузка честно» (владелец TG 6268) и «Развернуться только у стены» (TG 6070/6275, советник otvet-razvernutsya-05).
const vid = readFileSync("tools/etazhi-stranica/pokaz-vid.js", "utf8");
const obol = readFileSync("tools/etazhi-stranica/pokaz-obolochka.js", "utf8");
const telo = readFileSync("tools/etazhi-stranica/pokaz-telo.html", "utf8");
const pravilo = JSON.parse(readFileSync("tools/scout/rules/razvernutsya-u-steny.json", "utf8")) as Record<string, unknown>;
const RAZV = Object.fromEntries(Object.entries(pravilo).filter(([k]) => !k.startsWith("_")));

const luch = vid.slice(vid.indexOf("function luchDoSteny"), vid.indexOf("function uSteny"));
const uStenyKod = vid.slice(vid.indexOf("function uSteny"), vid.indexOf("\n  }\n", vid.indexOf("function uSteny")) + 5);

type Poza = { x: number; y: number; yaw: number };
function uSteny(R: { w: number; d: number; poly?: number[][] }, poza: Poza | null, pravila: unknown = RAZV): boolean {
  const f = new Function("RAZV", "allVariants", "cur", "D", "roomIdOf", "LIVE", `${luch}\n${uStenyKod}\nreturn uSteny();`);
  return f(pravila, () => [{ id: "v" }], 0, { rooms_geo: { living: R } }, () => "living", { scene: poza ? { pose: () => poza } : null }) as boolean;
}
const KOMNATA = { w: 362, d: 567, poly: [[0, 0], [362, 0], [362, 567], [0, 567]] };

describe("«Развернуться» — только у стены (TG 6275)", () => {
  it("лицом к стене в 60 см, сзади просторно → есть; курс 0 — к +y, 90 — к +x", () => {
    expect(uSteny(KOMNATA, { x: 180, y: 507, yaw: 0 })).toBe(true);        // до стены y=567 — 60 см, сзади 507
    expect(uSteny(KOMNATA, { x: 302, y: 280, yaw: 90 })).toBe(true);       // до стены x=362 — 60 см, сзади 302
  });
  it("лицом в комнату, стена сзади → нет; на середине комнаты → нет (замена, поворот камеры к предмету)", () => {
    expect(uSteny(KOMNATA, { x: 180, y: 507, yaw: 180 })).toBe(false);
    expect(uSteny(KOMNATA, { x: 180, y: 280, yaw: 0 })).toBe(false);
    expect(uSteny(KOMNATA, { x: 180, y: 280, yaw: 77 })).toBe(false);
  });
  it("впереди ровно 1 м и дальше — нет; узкий коридор (сзади тоже стена) — нет", () => {
    expect(uSteny(KOMNATA, { x: 180, y: 467, yaw: 0 })).toBe(false);       // 100 см — граница не включена
    expect(uSteny({ w: 120, d: 600 }, { x: 60, y: 300, yaw: 90 })).toBe(false);   // 60 см до стены и 60 см сзади: разворот ничего не даёт
  });
  it("косая стена: лучи веером ловят и срезанный угол", () => {
    const L = { w: 400, d: 400, poly: [[0, 0], [400, 0], [400, 300], [300, 400], [0, 400]] };   // срезанный угол
    expect(uSteny(L, { x: 340, y: 340, yaw: 45 })).toBe(true);             // впереди срез ≈ 14 см, сзади до угла 0,0 — 480 см
    expect(uSteny(L, { x: 200, y: 200, yaw: 45 })).toBe(false);            // середина — срез далеко
  });
  it("нет правила, позы или сцены — кнопки нет", () => {
    expect(uSteny(KOMNATA, { x: 180, y: 507, yaw: 0 }, null)).toBe(false);
    expect(uSteny(KOMNATA, null)).toBe(false);
  });
  it("кнопку решает `uSteny()`: без неё «встал» её не показывает; тап по предмету шагом не считается", () => {
    expect(vid).toContain("if (vProgulke() && uSteny()) razvorot(true);");
    expect(vid).toMatch(/var naPredmete = [^\n]*itemAt\(e\.clientX, e\.clientY\) >= 0;\n\s*if \(nazhal && !naPredmete/);
  });
  it("пороги — правило json, не код; сборка вставляет его в слой", () => {
    expect(vid).toContain("var RAZV = /*RAZV*/null;");
    expect(Object.keys(RAZV).sort()).toEqual(["luchi_grad", "szadi_bolshe_na_sm", "szadi_min_sm", "tesno_m2", "vperedi_sm", "vperedi_tesno_sm"]);
    expect(readFileSync("tools/etazhi-stranica/inject-pokaz.ts", "utf8")).toContain('replace("/*RAZV*/null"');
    expect(readFileSync("tools/etazhi-stranica/pokaz-sloy.json", "utf8")).toContain("vperedi_tesno_sm");
  });
});

describe("замена в «Интерьере» доходит до «3D вида» (Z36, TG 6287)", () => {
  const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
  const src = /  function flatData\(d\)\{[^\n]*\n/.exec(html)?.[0] ?? "";
  type V = { id: string; items: { msid: string }[] };
  const flatData = (d: { variants?: V[] } | null, variantItems: (v: V) => V["items"]) =>
    new Function("trData3d", "variantItems", `${src}\nreturn flatData(trData3d());`)(() => d, variantItems) as { variants?: V[] } | null;
  const staroe = [{ msid: "old" }], novoe = [{ msid: "new" }];
  it("сцена квартиры получает расстановку из «Интерьера» (живую и сохранённую правку), а не сырые items варианта", () => {
    const d = { variants: [{ id: "living", items: staroe }, { id: "bedroom", items: staroe }, { id: "hall", items: staroe }] };
    const r = flatData(d, (v) => (v.id === "living" ? novoe : v.id === "bedroom" ? [{ msid: "edited" }] : v.items))!;
    expect(r.variants!.map((v) => v.items[0]!.msid)).toEqual(["new", "edited", "old"]);
    expect(d.variants[0]!.items).toBe(staroe);                                   // исходные данные не трогаем
    expect(r.variants![2]).toBe(d.variants[2]);                                  // без правок — тот же вариант, без копии
  });
  it("нет данных или вариантов — отдаём как есть; сцену строим из flatData(), не из сырых данных", () => {
    expect(flatData(null, () => [])).toBeNull();
    const d = {}; expect(flatData(d, () => [])).toBe(d);
    expect(html).toContain("createFlatScene(cv,{data:flatData(trData3d()),");
    expect(html).not.toContain("createFlatScene(cv,{data:trData3d(),");
  });
});

describe("загрузка честно: плашка по вкладке и без «N из M» (TG 6268)", () => {
  it("«N из M» убрано из плашки; текст — своя фраза на вкладку, RU и EN", () => {
    expect(telo).not.toContain("gschet");
    expect(obol).not.toContain("gschet");
    const sl = JSON.parse(readFileSync("tools/etazhi-stranica/pokaz-i18n.json", "utf8")) as { ru: Record<string, string>; en: Record<string, string> };
    expect(sl.ru.gruzim_interyer).toBe("Загружаю интерьер…"); expect(sl.en.gruzim_interyer).toBe("Loading interior…");
    expect(sl.ru.gruzim_plan).toBe("Загружаю планировку…"); expect(sl.en.gruzim_plan).toBe("Loading plan…");
    expect(sl.ru.gruzim_tur).toBe("Загружаю 3D вид…"); expect(sl.en.gruzim_tur).toBe("Loading 3D view…");
    expect(sl.ru.gruzim_foto).toBe("Загружаю фотографии…"); expect(sl.en.gruzim_foto).toBe("Loading photos…");
    expect(sl.ru.iz).toBeUndefined();
  });
  it("«Планировка»: слой шлёт `gruz` с готовностью по чертежу этой комнаты — плашка стоит до этого", () => {
    expect(vid).toContain("var gp = ready() && shown === 'plan|' + want.komnata;");
    expect(vid).toContain("type: 'gruz', vid: 'plan'");
  });
  it("«Фото»: остальные снимки докачиваются по одному после текущего, выбранная комната — первой", () => {
    expect(obol).toContain("function fotoDalshe()");
    expect(obol).toContain("[...fotos(), ...vseFoto()]");
    expect(obol).toContain("if (!D || !$('photo').complete) return;");
    expect(obol).toContain("img.onload = () => { S.fotoBeda = ''; seredina(); gruzka(); fotoDalshe(); };");   // Z114: пришёл — снимаем «не загрузилось»
  });
});
