import { readFileSync } from "node:fs";

import { describe, expect, it } from "vitest";

import type { TrialOwnerPanel } from "@/contracts/trial";
import { ownerPanels, planFacts } from "@/lib/trial/repo-owner-plan";
import {
  addAt, areaText, clampOn, doorArc, geo, initOps, isChanged, labelAt, moveBy, nearestWall, newKey, placeLabels, rectGap, saveChunks, sameSheet, sheetRect, swingN, swingOf, touched,
  viewBox, wallWord, widen, type Op,
} from "@/lib/trial/plan-edit";

// Правка окон и дверей владельцем на странице итога Э4 (план try-skvoznoy-02, срез С4; T-try-S4): чистая логика страницы (`lib/trial/plan-edit.ts`) и
// сборка вида из плана для 3D и версии данных (`lib/trial/repo-owner-plan.ts`). Стена проёма — ближайшая (как у воркера `plan_edits._place`),
// окно — только на наружной; сдвиг и ширина в пределах стены; на сервер — только тронутые; площадь — из плана для 3D, одна с Planwalk.

/** Квартира 6×4 м: наружные стены по краю, перегородка x=300; дверь в перегородке, окно сверху. */
const PANEL: TrialOwnerPanel = {
  id: "p0", title: "Квартира", sheet: { x0: 100, y0: 50, pxPerCm: 0.5 },
  rooms: [{ id: "kitchen", srcId: "p0-r0", name: "Кухня", contour: [[0, 0], [300, 0], [300, 400], [0, 400]], areaM2: 10.5 },
    { id: "room-1", srcId: "p0-r1", name: "Комната", contour: [[300, 0], [600, 0], [600, 400], [300, 400]], areaM2: null }],
  walls: [{ a: [0, 0], b: [600, 0], t: 30, exterior: true }, { a: [600, 0], b: [600, 400], t: 30, exterior: true },
    { a: [600, 400], b: [0, 400], t: 30, exterior: true }, { a: [0, 400], b: [0, 0], t: 30, exterior: true },
    { a: [300, 0], b: [300, 400], t: 12, exterior: false }],
  openings: [{ key: "s0", kind: "door", c: [300, 200], widthCm: 80, exterior: false }, { key: "s1", kind: "window", c: [460, 0], widthCm: 120, exterior: true },
    { key: "s2", kind: "door", c: [2000, 2000], widthCm: 80, exterior: false }],
};
const GS = PANEL.walls.map(geo);
const op = (ops: Op[], key: string) => ops.find((o) => o.key === key)!;

describe("С4: правка окон и дверей — логика страницы", () => {
  it("проёмы сборки ложатся на ближайшую стену; без стены рядом — не рисуются и не правятся", () => {
    const ops = initOps(PANEL);
    expect(ops.map((o) => [o.key, o.wall, Math.round(o.t), o.w])).toEqual([["s0", 4, 200, 80], ["s1", 0, 460, 120]]);
    expect(ops.every((o) => !isChanged(o))).toBe(true);
    expect(nearestWall(GS, [150, 40])).toEqual({ wall: 0, s: 150 });
    expect(nearestWall(GS, [150, 200])).toBeNull();                                   // середина комнаты: стены дальше 60 см
    expect(nearestWall(GS, [295, 30])).toEqual({ wall: 4, s: 30 });                   // ближе всего перегородка
    expect(nearestWall(GS, [295, 30], 0, true)).toEqual({ wall: 0, s: 295 });         // окну перегородка не годится — верхняя наружная
  });

  it("сдвиг и ширина — в пределах стены, от углов не ближе 10 см; ширина 30…600", () => {
    expect(clampOn(400, 20, 80)).toEqual({ t: 50, w: 80 });
    expect(clampOn(400, 390, 80)).toEqual({ t: 350, w: 80 });
    expect(clampOn(400, 200, 10)).toEqual({ t: 200, w: 30 });
    expect(clampOn(400, 200, 900)).toEqual({ t: 200, w: 380 });
    const s0 = op(initOps(PANEL), "s0");
    expect(moveBy(s0, GS, 10).t).toBeCloseTo(210);
    expect(widen(s0, GS, 10).w).toBe(90);
    expect(isChanged(moveBy(s0, GS, 10))).toBe(true);
    expect(isChanged(moveBy(s0, GS, 0.3))).toBe(false);                               // меньше полусантиметра — не правка
  });

  it("добавить: окно — только на наружную стену; там, где нажали", () => {
    expect(addAt(GS, 4, [300, 100], "window", "uAAAAAAAAAAAA")).toBeNull();
    const d = addAt(GS, 4, [300, 100], "door", "uBBBBBBBBBBBB")!;
    expect([d.wall, d.t, d.w, d.orig]).toEqual([4, 100, 80, null]);
    const w = addAt(GS, 0, [150, 3], "window", "uCCCCCCCCCCCC")!;
    expect([w.wall, w.t, w.w]).toEqual([0, 150, 100]);
    expect(newKey(() => 0.5)).toMatch(/^u[a-z0-9]{12}$/);
  });

  it("«Сохранить»: только тронутые; свой новый, снятый до сохранения, не уходит; «проём» уходит дверью; куски по 30", () => {
    let ops = initOps(PANEL);
    expect(saveChunks(ops, GS)).toEqual([]);
    ops = ops.map((o) => (o.key === "s0" ? moveBy(widen(o, GS, 10), GS, 30) : o.key === "s1" ? { ...o, removed: true } : o));
    ops.push({ ...addAt(GS, 0, [150, 0], "window", "uNEWWIN000001")! }, { ...addAt(GS, 2, [100, 400], "door", "uGONE00000001")!, removed: true });
    expect(touched(ops).map((o) => o.key)).toEqual(["s0", "s1", "uNEWWIN000001"]);
    expect(saveChunks(ops, GS)).toEqual([[
      { key: "s0", kind: "door", c: [300, 230], w_cm: 90, removed: false },
      { key: "s1", kind: "window", c: [460, 0], w_cm: 120, removed: true },
      { key: "uNEWWIN000001", kind: "window", c: [150, 0], w_cm: 100, removed: false },
    ]]);
    const many: Op[] = Array.from({ length: 31 }, (_, i) => ({ key: `u${String(i).padStart(8, "0")}`, kind: "opening", wall: 0, t: 100, w: 80, orig: null, removed: false }));
    const parts = saveChunks(many, GS);
    expect(parts.map((p) => p.length)).toEqual([30, 1]);
    expect(parts[0]![0]!.kind).toBe("door");
  });

  it("рисунок: рамка с полем; дверь наружной стены — внутрь, перегородки — от середины; стена словами; площадь как в 3D", () => {
    const vb = viewBox(PANEL);
    expect(vb).toEqual({ x: -130, y: -130, w: 860, h: 660 });
    expect(swingN(GS[0]!, 300, [300, 200])).toEqual([-0, 1]);                         // верхняя стена: внутрь — вниз
    expect(wallWord(GS[0]!, [300, 200])).toBe("на стене сверху");
    expect(wallWord(GS[1]!, [300, 200])).toBe("на стене справа");
    expect(wallWord(GS[4]!, [300, 200])).toBe("на перегородке");
    expect(areaText(5.93)).toBe("5,93 м²");                                           // не округляем (TG 4196)
    expect(areaText(14.95)).toBe("14,95 м²");
    expect(areaText(6)).toBe("6 м²");
  });

  it("площадь: 3D (Planwalk) пишет то же число, что 2D, — без округления (наша правка vendor-файла)", () => {
    const pw = readFileSync("public/vendor/planwalk/planwalk.html", "utf8");
    const fn = pw.match(/function Ko\(n,e=!1,t=vt\(\)\)\{return`[^`]*`\}/);          // обновили сборку и имена другие — перенести правку (README рядом)
    expect(fn).not.toBeNull();
    const m2 = new Function(`${fn![0]};return Ko`)() as (n: number, est: boolean, lang: string) => string;
    for (const v of [5.93, 14.95, 13.27, 6, 8.2, 0.3, 112.05]) expect(m2(v, false, "ru").replace(/\s*m²$/, " м²")).toBe(areaText(v));
  });

  const box4 = (x0: number, y0: number, x1: number, y1: number): [number, number][] => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
  const FS = { n: 26, a: 21 };
  const text = (L: ReturnType<typeof labelAt>) => L!.lines.map((l) => l.s);

  it("подпись — по центру комнаты; на дуге двери не стоит", () => {
    const L = labelAt(box4(0, 0, 400, 300), "Кухня", "10,5 м²", [], FS)!;
    expect(L.p[0]).toBeCloseTo(200, -1);
    expect(L.p[1]).toBeCloseTo(150, -1);
    expect([text(L), L.rot, L.halo]).toEqual([["Кухня", "10,5 м²"], false, false]);
    const arc = { c: [200, 150] as [number, number], r: 80 };                          // дуга ровно в середине — подпись уходит с неё
    const D = labelAt(box4(0, 0, 400, 300), "Кухня", "10,5 м²", [arc], FS)!;
    const nx = Math.max(D.box[0] - arc.c[0], 0, arc.c[0] - D.box[2]), ny = Math.max(D.box[1] - arc.c[1], 0, arc.c[1] - D.box[3]);
    expect(Math.hypot(nx, ny)).toBeGreaterThanOrEqual(80);
  });

  it("Г-образная комната: подпись внутри, в широкой части, а не в центре масс снаружи", () => {
    const L = labelAt([[0, 0], [600, 0], [600, 120], [200, 120], [200, 600], [0, 600]], "Прихожая", "9,9 м²", [], FS)!;
    const [x, y] = L.p;
    expect(x < 200 || y < 120).toBe(true);
    expect([L.halo, L.box[0] >= 0 && L.box[1] >= 0]).toEqual([false, true]);
  });

  it("подпись — не на теле стены: контур по осям, стена 30 см съедает по 15 см с краёв", () => {
    const walls = [geo({ a: [0, 0], b: [600, 0], t: 30, exterior: true }), geo({ a: [0, 100], b: [600, 100], t: 30, exterior: true })];
    const L = labelAt(box4(0, 0, 600, 100), "Комната 3", "2,2 м²", [], FS, walls)!;
    expect(L.halo).toBe(false);
    expect(L.box[1]).toBeGreaterThanOrEqual(15);
    expect(L.box[3]).toBeLessThanOrEqual(85);
  });

  it("узкое помещение: шрифт меньше, потом имя по словам, потом боком — площадь остаётся", () => {
    const small = labelAt(box4(0, 0, 150, 300), "Гардеробная", "2,1 м²", [], FS)!;
    expect(small.lines[0]!.size).toBeLessThan(FS.n);
    const wrapped = labelAt(box4(0, 0, 110, 300), "Помещение 12", "2,9 м²", [], FS)!;
    expect(text(wrapped)).toEqual(["Помещение", "12", "2,9 м²"]);
    const side = labelAt(box4(0, 0, 60, 400), "Балкон", "2 м²", [], FS)!;
    expect([side.rot, side.halo, text(side)]).toEqual([true, false, ["Балкон", "2 м²"]]);
  });

  it("крошечная комната: имя и площадь всё равно на плане — с обводкой", () => {
    const L = labelAt(box4(0, 0, 60, 60), "Гардеробная", "2,1 м²", [], FS)!;
    expect(L.halo).toBe(true);
    expect(text(L)).toEqual(["Гардеробная", "2,1 м²"]);
    expect(labelAt(box4(0, 0, 60, 60), "", null, [], FS)).toBeNull();
  });

  it("соседние тесные комнаты: подписи не налезают друг на друга, площадь есть у каждой (кадр kazan-14704918: «Помещение … Помещение» в одну строку)", () => {
    const rooms = [{ contour: box4(0, 0, 110, 160), name: "Помещение 1", area: "2,9 м²" }, { contour: box4(110, 0, 200, 160), name: "Помещение 2", area: "1,9 м²" },
      { contour: box4(0, 160, 600, 600), name: "Комната 1", area: "14 м²" }];
    const walls = [geo({ a: [110, 0], b: [110, 160], t: 12, exterior: false }), geo({ a: [0, 160], b: [600, 160], t: 12, exterior: false })];
    const Ls = placeLabels(rooms, [], FS, walls);
    for (let i = 0; i < Ls.length; i++) for (let j = i + 1; j < Ls.length; j++) expect(rectGap(Ls[i]!.box, Ls[j]!.box)).toBeGreaterThanOrEqual(0);
    expect(Ls.map((L) => L!.lines.filter((l) => l.area).map((l) => l.s))).toEqual([["2,9 м²"], ["1,9 м²"], ["14 м²"]]);
    expect(Ls[2]!.lines[0]!.size).toBe(FS.n);                                          // просторная — крупно
  });

  it("лист в том же масштабе: рамка листа в см панели; другой формы (превью PDF, повёрнут) — не тот же лист", () => {
    expect(sheetRect({ x0: 100, y0: 50, pxPerCm: 0.5 }, { w: 1200, h: 900 })).toEqual({ x: -200, y: -100, w: 2400, h: 1800 });
    expect(sameSheet({ w: 600, h: 450 }, { w: 1200, h: 900 })).toBe(true);              // уменьшенная копия того же листа
    expect(sameSheet({ w: 900, h: 1200 }, { w: 1200, h: 900 })).toBe(false);
  });
});

describe("С4: вид для страницы из плана для 3D и версии данных", () => {
  const PLAN = JSON.stringify({ units: "m", levels: [{ rooms: [{ area: 10.5 }, { area: 0 }, {}], walls: [
    { from: [0, 0], to: [6, 0], kind: "exterior" }, { from: [3, 0], to: [3, 4], kind: "partition" }, { from: [1, 1], to: [1.001, 1] },
    { from: [0, 0], to: [0, 4], thickness: 0.2 }] }] });

  it("площади по id комнаты результата, стены в см с толщиной своей или по виду; короткая стена и кривой план — мимо", () => {
    const f = planFacts(PLAN);
    expect([...f.areas]).toEqual([["p0-r0", 10.5]]);
    expect(f.walls.get("p0")).toEqual([{ a: [0, 0], b: [600, 0], t: 30, exterior: true }, { a: [300, 0], b: [300, 400], t: 8, exterior: false },
      { a: [0, 0], b: [0, 400], t: 20, exterior: false }]);
    expect(planFacts("{").areas.size).toBe(0);
    expect(planFacts(null).walls.size).toBe(0);
    expect(planFacts(JSON.stringify({ units: "cm", levels: [{ rooms: [{ area: 105000 }] }] })).areas.get("p0-r0")).toBe(10.5);
  });

  it("панели сборки: площадь — из плана, не из сборки; проём без ключа — `s<номер>`, кривой проём пропущен с номером", () => {
    const bundle = { trial: { panels: [{ id: "p0", title: "Квартира", sheet: { x0: 1, y0: 2, pxPerCm: 0 },
      rooms: [{ id: "kitchen", src_id: "p0-r0", name: "Кухня", areaM2: 99, contour: [[0, 0], [300, 0], [300, 400]] }, { id: "bad", contour: [[0, 0]] }],
      openings: [{ kind: "door", c: "x", widthCm: 80 }, { kind: "window", c: [460, 0], widthCm: 120, exterior: true }, { key: "uMINE0001", kind: "door", c: [1, 1], widthCm: 70 }] }] } };
    const [p] = ownerPanels(bundle, planFacts(PLAN));
    expect(p!.sheet).toBeNull();                                                      // рамка без масштаба — как нет рамки
    expect(p!.rooms).toEqual([{ id: "kitchen", srcId: "p0-r0", name: "Кухня", contour: [[0, 0], [300, 0], [300, 400]], areaM2: 10.5 }]);
    expect(p!.walls).toHaveLength(3);
    expect(p!.openings.map((o) => o.key)).toEqual(["s1", "uMINE0001"]);
    expect(ownerPanels(null, planFacts(PLAN))).toEqual([]);
  });
});

// Сторона открывания двери на 2D-плане владельца (T-20261202-1, ц4): дуга по `openings[].swing` итога; нет поля — прежняя картинка (запасное правило).
describe("ц4: сторона открывания двери на плане владельца", () => {
  const G = GS[4]!;                                        // перегородка x=300, a→b вниз: u=[0,1], n=[-1,0]
  const base = { t: 200, w: 80 };
  const CEN: Pt = [300, 200];
  type Pt = [number, number];

  it("swing +1 и −1 дают дугу в разные стороны; петля a/b — у разных концов проёма", () => {
    const plus = doorArc(G, { ...base, swing: { side: 1, hinge: "a" } }, CEN), minus = doorArc(G, { ...base, swing: { side: -1, hinge: "a" } }, CEN);
    expect(plus.leaf[0]).toBeLessThan(300);                 // +n = влево
    expect(minus.leaf[0]).toBeGreaterThan(300);             // −n = вправо
    expect(plus.sweep).not.toBe(minus.sweep);
    expect(plus.hinge).toEqual([300, 160]);
    const hb = doorArc(G, { ...base, swing: { side: 1, hinge: "b" } }, CEN);
    expect(hb.hinge).toEqual([300, 240]);
    expect(hb.close).toEqual([300, 160]);
  });

  it("без swing — прежняя картинка: запасное правило swingN, петля у начала стены", () => {
    const d = doorArc(G, base, CEN), nn = swingN(G, 200, CEN);
    expect(d.nn).toEqual(nn);
    expect(d.hinge).toEqual([300, 160]);
    expect(d.leaf).toEqual([300 + nn[0] * 80, 160 + nn[1] * 80]);
    expect(d.close).toEqual([300, 240]);
  });

  it("итог → стена: swingOf переводит вектор и петлю; вдоль стены и кривое — как нет поля", () => {
    expect(swingOf(G, [300, 200], { n: [-1, 0] })).toEqual({ side: 1 });                               // петли в данных нет
    expect(swingOf(G, [300, 200], { n: [1, 0], h: [300, 160] })).toEqual({ side: -1, hinge: "a" });
    expect(swingOf(G, [300, 200], { n: [1, 0], h: [300, 240] })).toEqual({ side: -1, hinge: "b" });
    expect(swingOf(G, [300, 200], { n: [0, 1] })).toBeUndefined();
    expect(swingOf(G, [300, 200], undefined)).toBeUndefined();
    const rev = geo({ a: [300, 400], b: [300, 0], t: 12, exterior: false });                          // стена развёрнута b→a: тот же итог — та же дуга в мире
    const w1 = doorArc(G, { ...base, swing: swingOf(G, [300, 200], { n: [1, 0], h: [300, 160] }) }, CEN);
    const w2 = doorArc(rev, { ...base, swing: swingOf(rev, [300, 200], { n: [1, 0], h: [300, 160] }) }, CEN);
    expect([w2.hinge, w2.leaf]).toEqual([w1.hinge, w1.leaf]);
  });

  it("панель владельца несёт swing из сборки; кривой — отбрасывается; initOps кладёт его на стену; окну не нужен", () => {
    const bundle = { trial: { panels: [{ id: "p0", title: "К", rooms: [], openings: [
      { key: "d1", kind: "door", c: [300, 200], widthCm: 80, swing: { n: [1, 0], h: [300, 160] } },
      { key: "d2", kind: "door", c: [300, 300], widthCm: 80, swing: { n: "x" } },
      { key: "w1", kind: "window", c: [460, 0], widthCm: 120, exterior: true, swing: { n: [0, 1] } }] }] } };
    const [p] = ownerPanels(bundle, planFacts(null));
    expect(p!.openings[0]!.swing).toEqual({ n: [1, 0], h: [300, 160] });
    expect(p!.openings[1]!.swing).toBeUndefined();
    const ops = initOps({ ...PANEL, openings: p!.openings });
    expect(op(ops, "d1").swing).toEqual({ side: -1, hinge: "a" });
    expect(op(ops, "d2").swing).toBeUndefined();
    expect(op(ops, "w1").swing).toBeUndefined();
    expect(isChanged(op(ops, "d1"))).toBe(false);          // сторона — не правка владельца
  });
});

describe("панели сборки: sheet.h", () => {
  it("h из 9 конечных чисел переходит в вид; иначе поля нет (рамка как раньше)", () => {
    const mk = (h: unknown) => ({ trial: { panels: [{ id: "p0", sheet: { x0: 1, y0: 2, pxPerCm: 3, ...(h === undefined ? {} : { h }) }, rooms: [], openings: [] }] } });
    const ok = [1, 0, 0, 0, 1, 0, 0, 0, 1];
    expect(ownerPanels(mk(ok), planFacts(null))[0]!.sheet).toEqual({ x0: 1, y0: 2, pxPerCm: 3, h: ok });
    expect(ownerPanels(mk(undefined), planFacts(null))[0]!.sheet).toEqual({ x0: 1, y0: 2, pxPerCm: 3 });
    expect(ownerPanels(mk([1, 2]), planFacts(null))[0]!.sheet).toEqual({ x0: 1, y0: 2, pxPerCm: 3 });
    expect(ownerPanels(mk([...ok.slice(0, 8), null]), planFacts(null))[0]!.sheet).toEqual({ x0: 1, y0: 2, pxPerCm: 3 });
  });
});
