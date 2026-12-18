import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import { editorLimits, injectTour } from "@/lib/trial/tour-page";

// РЕДАКТОР ПЛАНА ТУРА /try, СТРАНИЦА (план try-redaktor-plana-01, фаза 2; владелец TG 2366/2367/2368/2372; директор router 29.11).
// Р1 честная причина вместо «Не получилось сохранить» · Р2 площадь = Д × Ш до сотых · Р3 комната перестраивается сразу · Р4 тяга стены ·
// Р5 вид проёма и пределы · Р6 оранжевые «Добавить окно / дверь / проём». Тест гоняет настоящий код `index.html` (блок `TRED PURE` и
// куски вокруг него вырезаны) на заглушках; пределы двери — из `tools/scout/rules/plan-editor.json`, своего набора нет.
// КОНТРОЛЬ «минус»: `REDAKTOR_PAGE=<index.html базы 88c07d634>` — тесты страницы красные (там этого кода нет).
const html = readFileSync(process.env.REDAKTOR_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };

// от таблицы текстов до `TRE_KEY`: TRE_TXT, блок TRED PURE, TRED, trErrKey и тексты Р1
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const NAMES = ["TRE_TXT", "TRED_DEF", "TRED", "tredLim", "tredErr", "trErrKey", "tredR2", "trAreaWL", "trAreaToDims", "trPolyArea", "trRoomScale", "tredOwner",
  "trDraftPanel", "trOverlap", "trOverlapNew", "trWallFrom", "trWallMove", "trApplyGeo", "trOpeningCheck", "trOpeningStd", "trAreaOpen", "trDimsDraft",
  "trAreaOf", "trBoxOf", "trContourArea", "trAreaMoved", "trApplyContours", "tredFit", "trWallPiece", "trWallEndWall", "trOpeningCtx", "trEndSnap", "trOutlineHas", "trWallReach", "trWallStick"];
function load(win: Record<string, unknown> = {}) {
  if (!head) return {} as Record<string, any>;
  const body = `${head}\n;return {${NAMES.map((n) => `${n}: typeof ${n}==='undefined'?undefined:${n}`).join(",")}};`;
  return new Function("window", body)(win) as Record<string, any>;
}
const L = load();

describe("Р1 · честная причина вместо «Не получилось сохранить»", () => {
  it("блок TRED PURE есть на странице", () => {
    expect(html.includes("// TRED PURE START") && html.includes("// TRED PURE END")).toBe(true);
    expect(typeof L.tredErr).toBe("function");
  });
  it("409 reader_etazhi (настоящее тело прода) → своя строка RU/EN с причиной, а не `_`", () => {
    const body = { ok: false, error: "reader_etazhi", message: { ru: "Эта проверка читает план путём Этажей: …", en: "This check reads the plan the Etazhi way: …" } };
    const key = L.trErrKey({ status: 409 }, body);
    expect(key).toBe("reader_etazhi");
    const [ru, en] = L.TRE_TXT[key];
    expect(ru).toMatch(/Этаж/);
    expect(en).toMatch(/Etazhi/);
    expect(ru).not.toBe(L.TRE_TXT._[0]);
    expect(en).not.toBe(L.TRE_TXT._[1]);
  });
  it("неизвестный код с message — фраза сервера на языке страницы", () => {
    const key = L.trErrKey({ status: 409 }, { ok: false, error: "novyj_kod", message: { ru: "Фраза сервера", en: "Server phrase" } });
    expect(L.TRE_TXT[key]).toEqual(["Фраза сервера", "Server phrase"]);
  });
  it("5xx без тела — «Не получилось сохранить (код 502)», `_` без кода остаётся только как запасной", () => {
    const key = L.trErrKey({ status: 502 }, {});
    expect(L.TRE_TXT[key][0]).toContain("(код 502)");
    expect(L.TRE_TXT[key][1]).toContain("(code 502)");
  });
  it("известные коды сервера (door_width, wall_short, stale) не затираются фразой сервера", () => {
    for (const c of ["wall_short", "stale", "busy", "forbidden"]) expect(L.tredErr(L.TRE_TXT, 422, { error: c, message: { ru: "x", en: "y" } }).key).toBe(c);
  });
  it("три места сохранения берут причину через trErrKey (окно комнаты, «Окна и двери», «Подтвердить»)", () => {
    expect(html).toContain("say(trErrKey(r,j));");
    expect(html).toContain("err=trErrKey(r,j); break outer;");
    expect(html).toContain("const c=r?trErrKey(r,j):'offline';");
    expect(html).not.toContain("say(j.error||'_')");
  });
});

// НАСТОЯЩИЙ ПАКЕТ ПЛАНА (задание Этажей, `bundle-1-v1-walls.json`, одна панель; без ключей, id задания и листа): прямоугольные «Комната 1/2», Г-образная
// «Кухня» (охват 626×302 = 18,91 м², контур 15,11 м², подпись листа 10) и «Санузел», стоящий внутри охвата кухни; проёмы — как на листе
const PANEL = {
  id: "p0",
  rooms: [
    { id: "other-1", name: "Комната 1", bbox: { x: 11, y: 11, w: 626, d: 233 }, areaM2: 14.59, contour: [[11, 11], [637, 11], [637, 244], [11, 244]], flags: [] },
    { id: "living", name: "Комната 2", bbox: { x: 11, y: 244, w: 626, d: 314 }, areaM2: 19.66, contour: [[11, 244], [637, 244], [637, 558], [11, 558]], flags: [] },
    { id: "kitchen-1", name: "Кухня", bbox: { x: 11, y: 558, w: 626, d: 302 }, areaM2: 10, contour: [[11, 558], [637, 558], [637, 860], [429, 860], [429, 675], [224, 675], [224, 860], [11, 860]], flags: ["area_from_label"] },
    { id: "bathroom-1", name: "Санузел", bbox: { x: 224, y: 675, w: 205, d: 185 }, areaM2: 3.79, contour: [[224, 675], [429, 675], [429, 860], [224, 860]], flags: [] },
  ],
  openings: [
    { kind: "window", c: [637, 105.5], widthCm: 115, exterior: true }, { kind: "window", c: [637, 394], widthCm: 180, exterior: true },
    { kind: "window", c: [637, 698], widthCm: 118, exterior: true }, { kind: "door", c: [124.5, 860], widthCm: 87, exterior: true },
    { kind: "door", c: [104, 244], widthCm: 78, exterior: false }, { kind: "door", c: [105, 558], widthCm: 76, exterior: false },
    { kind: "door", c: [224, 803.5], widthCm: 77, exterior: false },
  ],
};

describe("Р2 · площадь = ширина × длина до сотых", () => {
  it("3,8 × 5,52 → 20,98 (владелец TG 2366), а не 18,3", () => {
    expect(L.trAreaWL(3.8, 5.52)).toBe(20.98);
    // прежняя пропорция при «заполнении охвата» 0,872 (A0/(W0·L0) у непрямоугольной комнаты) — то самое 18,3
    const old = (a0: number, w0: number, d0: number, w: number, d: number) => a0 * (w / w0) * (d / d0);
    expect(Math.round(old(0.872 * 20.976, 3.8, 5.52, 3.8, 5.52) * 10) / 10).toBe(18.3);
  });
  it("округление до сотых: 5,555 × 2 → 11,11; границы 0,5 × 0,5 и 50 × 50; ноль и мусор → 0", () => {
    expect(L.trAreaWL(5.555, 2)).toBe(11.11);
    expect(L.trAreaWL(0.5, 0.5)).toBe(0.25);
    expect(L.trAreaWL(50, 50)).toBe(2500);
    expect(L.trAreaWL(0, 3)).toBe(0);
    expect(L.trAreaWL(NaN, 3)).toBe(0);
  });
  it("ввод площади → стороны в том же отношении, до сотых: 20,98 при 3,8/5,52 → 3,80 × 5,52", () => {
    expect(L.trAreaToDims(20.98, 3.8, 5.52)).toEqual([3.8, 5.52]);
    const [w, l] = L.trAreaToDims(20, 4, 4);
    expect([w, l]).toEqual([4.47, 4.47]);
    expect(L.trAreaToDims(0, 4, 4)).toEqual([4, 4]);
  });
  it("настоящий пакет: охват Кухни 6,26 × 3,02 → 18,91; 3,8 × 5,52 даёт 20,98 при любом контуре и подписи листа (areaM2 = 10 не участвует)", () => {
    const k = PANEL.rooms.find((r) => r.id === "kitchen-1")!;
    expect(L.trAreaWL(k.bbox.w / 100, k.bbox.d / 100)).toBe(18.91);
    expect(L.trAreaWL(3.8, 5.52)).toBe(20.98);
  });
  it("страница: окно правки и подпись плана считают trAreaWL; пропорции tcfArea на странице нет", () => {
    expect(html).not.toContain("tcfArea");
    expect(html).toContain("value=\"${trFmt(AO.area,2)}\"");
    expect(html).toContain("Ai.value=trFmt(n!=null?n:AO.rect?trAreaWL(w,l):AO.area,2)");
    expect(html).toContain("d.w>0&&d.d>0?trAreaWL(d.w/100,d.d/100):a0");
  });
});

type Pt = [number, number];
type RoomT = { id: string; bbox: { x: number; y: number; w: number; d: number }; contour: Pt[]; areaM2: number };
const living = PANEL.rooms[1]!;
const near = (a: Pt, b: Pt, e = 0.2) => Math.hypot(a[0] - b[0], a[1] - b[1]) <= e;

describe("Р3 · комната перестраивается на плане сразу", () => {
  it("trRoomScale = математика сервера room_edits._scaled: от центра охвата, контур и охват до 0,1 см, площадь Ш × Д", () => {
    const t = L.trRoomScale(living, 380, 552);
    const r = t.room as RoomT;
    expect(r.bbox).toEqual({ x: 134, y: 125, w: 380, d: 552 });   // центр охвата 324 × 401 остаётся
    expect(r.contour[0]).toEqual([134, 125]);
    expect(r.contour[2]).toEqual([514, 677]);
    expect(r.areaM2).toBe(20.98);
    expect(t.inv(t.f([200, 300] as Pt)).map((v: number) => Math.round(v))).toEqual([200, 300]);
    expect(living.bbox).toEqual({ x: 11, y: 244, w: 626, d: 314 });   // исходная комната не тронута
  });
  it("trDraftPanel: проём своей комнаты едет с ней, соседи и чужие проёмы стоят; inv возвращает исходные координаты", () => {
    const t = L.trDraftPanel(PANEL, { living: { w: 380, d: 552 } }, 45);
    const rooms = t.panel.rooms as RoomT[];
    expect(rooms[0]).toBe(PANEL.rooms[0]);          // «Комната 1» — тот же объект, не копия
    expect(rooms[2]).toBe(PANEL.rooms[2]);
    const win = t.panel.openings[1];                // окно на правой стене «Комнаты 2» (637, 394)
    expect(win.c[0]).toBeCloseTo(514, 0);
    expect(near(t.inv(win.c) as Pt, [637, 394], 0.3)).toBe(true);
    const P = rooms[1]!.contour;
    const dist = Math.min(...P.map((a, i) => { const b = P[(i + 1) % P.length]!, dx = b[0] - a[0], dy = b[1] - a[1], q = dx * dx + dy * dy, tt = Math.max(0, Math.min(1, ((win.c[0] - a[0]) * dx + (win.c[1] - a[1]) * dy) / q)); return Math.hypot(win.c[0] - a[0] - tt * dx, win.c[1] - a[1] - tt * dy); }));
    expect(dist).toBeLessThan(1.5);                 // проём остался на стене перестроенной комнаты
    expect(t.panel.openings[0].c).toEqual([637, 105.5]);   // окно «Комнаты 1» не двигалось
    expect(t.panel.openings[3].c).toEqual([124.5, 860]);   // дверь кухни — тоже
    expect(L.trDraftPanel(PANEL, {}, 45).panel).toBe(PANEL);   // нет правок — та же панель
  });
  it("нахлёст: «Комната 2» 3,8 × 5,52 наезжает на «Комнату 1» и «Кухню», не на «Санузел»; до правки нахлёста нет; уменьшение — тоже нет", () => {
    const after = (L.trDraftPanel(PANEL, { living: { w: 380, d: 552 } }, 45).panel.rooms) as RoomT[];
    expect(L.trOverlapNew(PANEL.rooms, after, "living", 12).sort()).toEqual(["kitchen-1", "other-1"]);
    expect(L.trOverlap(PANEL.rooms, "living", 12)).toEqual([]);
    const small = (L.trDraftPanel(PANEL, { living: { w: 500, d: 250 } }, 45).panel.rooms) as RoomT[];
    expect(L.trOverlapNew(PANEL.rooms, small, "living", 12)).toEqual([]);
  });
  it("Санузел внутри охвата Кухни — не нахлёст (контур Г-образный), настоящий пакет", () => {
    expect(L.trOverlap(PANEL.rooms, "kitchen-1", 12)).toEqual([]);
    expect(L.trOverlap(PANEL.rooms, "bathroom-1", 12)).toEqual([]);
  });
  // страница: те же функции в настоящем коде (`tcfSizes`/`tcfPanels`/`tcfReplan`), заглушки — D, TCF, trPlanLayout
  const pageSrc = cut("const TRE_PREV=", "// черновики с сервера");
  function world(rooms: Record<string, { name?: string; w: number; d: number }>, prev?: { id: string; w: number; d: number }) {
    const calls: unknown[][] = [];
    const D: Record<string, any> = { trial: { panels: [PANEL] }, plan: { trTf: [], rooms: [] } };
    const TCF = { rooms, ed: { openings: [] } };
    const body = `${head}\n${pageSrc}\nif(preview)Object.assign(TRE_PREV,preview);return {tcfSizes,tcfPanels,tcfReplan,tcfUnmap,TRE_PREV,get TCF_OV(){return TCF_OV;}};`;
    const f = new Function("window", "D", "TCF", "TR_WALL_NEAR", "trPlanLayout", "tcfPanelsOpen", "troGoneIds", "TRO", "preview", body)(
      {}, D, TCF, 45, (pn: unknown, base: unknown) => { calls.push([pn, base]); return { rooms: ["R"], labels: [], ops: [], tf: ["T"] }; }, () => D.trial.panels, () => ({}), { gone: {} }, prev) as Record<string, any>;   // troGoneIds: удалённых комнат нет
    return { f, D, calls };
  }
  it("tcfPanels/tcfReplan: черновик размеров → панель перестроена, схема плана собрана заново от рамки «как прочитано», неизменная — та же", () => {
    const w = world({ living: { name: "x", w: 380, d: 552 } });
    const PN = w.f.tcfPanels() as { rooms: RoomT[] }[];
    expect(PN[0]!.rooms[1]!.bbox).toEqual({ x: 134, y: 125, w: 380, d: 552 });
    w.f.tcfReplan();
    expect(w.calls.length).toBe(1);
    expect(w.calls[0]![1]).toBe(w.D.trial.panels);        // BASE = панели как прочитано (рамка листа не уезжает)
    expect(w.D.plan.rooms).toEqual(["R"]);
    expect(w.f.TCF_OV).toEqual({ living: expect.arrayContaining(["kitchen-1", "other-1"]) });
    const none = world({});
    expect(none.f.tcfPanels()).toBe(none.D.trial.panels);
  });
  it("живой предпросмотр (TRE_PREV) перекрывает черновик; имя без размеров (w=0) комнату не перестраивает", () => {
    const w = world({ living: { name: "x", w: 0, d: 0 } }, { id: "kitchen-1", w: 700, d: 302 });
    expect(w.f.tcfSizes()).toEqual({ "kitchen-1": { w: 700, d: 302 } });
  });
  it("страница: сохранение черновика и «Отмена» перестраивают план; окно показывает «Наезжает на»; плана-«рамка»", () => {
    expect(html).toContain("const prev=()=>{");
    expect(html).toContain("tcfReplan(); tcfPlanRedraw();");
    expect(html).toContain("TCF.rooms[id]={name, w:kc?w_cm:dd.w, d:kc?d_cm:dd.d, contour:kc}; TRE_PREV.id='';");
    expect(html).toContain("data-tr-overlap");
    expect(html).toContain("tcfUnmap(panel,troC(op))");
    expect(html).toContain("function trPlanLayout(PN,BASE)");
  });
});

describe("Р4 · тяга общей стены", () => {
  const rooms = PANEL.rooms;
  const lim = { side_min_cm: 50, wall_gap_cm: 10 };
  const edgeY = { a: [11, 244] as Pt, u: [1, 0] as Pt, L: 626 };            // общая стена «Комнаты 1» и «Комнаты 2» (y = 244)
  it("стена найдена по геометрии: ребро и ребро соседа на той же линии — без id", () => {
    const w = L.trWallFrom(rooms, edgeY, 12);
    expect(w.axis).toBe("y"); expect(w.pos).toBe(244);
    expect(w.edges.map((e: { room: string }) => e.room).sort()).toEqual(["living", "other-1"]);
    expect(L.trWallFrom(rooms, { a: [0, 0], u: [0.6, 0.8], L: 100 }, 12).skew).toBe(true);   // косую не тянем
  });
  it("сдвиг на +50 см: одна комната растёт, другая убывает на столько же — сумма площадей та же; дверь на стене едет, чужая стоит", () => {
    const w = L.trWallFrom(rooms, edgeY, 12);
    const r = L.trWallMove(rooms, PANEL.openings, w, 50, lim, 45);
    expect(r.ok).toBe(true);
    const a = Object.fromEntries(r.areas.map((x: { id: string; before: number; after: number }) => [x.id, x]));
    expect([a["other-1"].before, a["other-1"].after]).toEqual([14.59, 17.72]);
    expect([a.living.before, a.living.after]).toEqual([19.66, 16.53]);
    expect(Math.round((a["other-1"].after + a.living.after) * 100)).toBe(Math.round((a["other-1"].before + a.living.before) * 100));
    expect(r.moves).toEqual([{ i: 4, c: [104, 294] }]);               // дверь (104, 244) — на самой стене; остальные стоят
    expect(r.rooms.find((x: { id: string }) => x.id === "living").bbox).toEqual({ x: 11, y: 294, w: 626, d: 264 });
    expect(rooms[1]!.bbox.y).toBe(244);                               // исходные данные не тронуты
  });
  it("сторона меньше 0,5 м — отказ с причиной side_min; в пределах — можно", () => {
    const w = L.trWallFrom(rooms, edgeY, 12);
    expect(L.trWallMove(rooms, [], w, 270, lim, 45)).toMatchObject({ ok: false, reason: "side_min", room: "living" });   // 314 − 270 = 44
    expect(L.trWallMove(rooms, [], w, -200, lim, 45)).toMatchObject({ ok: false, reason: "side_min", room: "other-1" });  // 233 − 200 = 33
    expect(L.trWallMove(rooms, [], w, 260, lim, 45).ok).toBe(true);   // 314 − 260 = 54 ≥ 50
  });
  it("стена вплотную к соседней (ребро короче 10 см) — отказ wall_gap", () => {
    const e = { a: [429, 860] as Pt, u: [0, -1] as Pt, L: 185 };      // стена Санузела со стороны Кухни
    const w = L.trWallFrom(rooms, e, 12);
    expect(w.axis).toBe("x");
    expect(L.trWallMove(rooms, [], w, -200, lim, 45)).toMatchObject({ ok: false, reason: "wall_gap" });
    expect(L.trWallMove(rooms, [], w, 25, lim, 45).ok).toBe(true);
  });
  it("trApplyGeo: контуры и центры проёмов ложатся на панель; без сдвига — та же панель", () => {
    const w = L.trWallFrom(rooms, edgeY, 12), r = L.trWallMove(rooms, PANEL.openings, w, 50, lim, 45);
    const ov = { rooms: Object.fromEntries(r.rooms.map((x: { id: string }) => [x.id, x])), c: { "p0|s4": [104, 294] } };
    const p = L.trApplyGeo(PANEL, ov);
    expect(p.rooms[1].areaM2).toBe(16.53); expect(p.rooms[0].areaM2).toBe(17.72);
    expect(p.rooms[2]).toBe(PANEL.rooms[2]);
    expect(p.openings[4].c).toEqual([104, 294]); expect(p.openings[0]).toBe(PANEL.openings[0]);
    expect(L.trApplyGeo(PANEL, null)).toBe(PANEL);
  });
  it("страница (S4): «Двигать стену», пометка «не сохранено» с «Сохранить стены» и «Сбросить стены», тяга уходит на сервер контурами, окна и двери едут со стеной", () => {
    expect(html).toContain('data-tr-op-kind="wall"');
    expect(html).toContain("function troWallStart()");
    expect(html).toContain("data-tr-op=\"wallreset\"");
    expect(html).not.toContain("walls_unsaved");        // отказа «стены не сохраняются» больше нет
    expect(html).not.toContain("troWallBlock");         // и блокировки окон и дверей при сдвиге — тоже
    expect(html).toContain("tcfPost('room-edit',{k:trKey(), request_id:trReqId(), room:id, name:trRoomTitle(id),");
    expect(html).toContain("contour:g.contour, draft:true}");
    expect(html).toContain("const troToSend=()=>");
    expect(html).toContain("TRG.ov=null; TRG.cuts=[]; TRO.nw=null; TRO.nwMode=false; TRO.on=false; TRO.ops={}");   // после «Сохранить» несохранённый сдвиг снят, контуры приходят из `GET edits`
    expect(html).toContain("if(err==='wall_short'&&ov)err='wall_opening';");
    // тексты отказов Р4 и сервера (S4) — в `Object.assign(TRE_TXT, …)` ниже, RU и EN у каждого
    for (const c of ["wall_opening", "wall_sized", "bad_contour", "side_min", "side_max"]) expect(html, c).toMatch(new RegExp(`\\n  ${c}:\\[[\`'][^\\n]+,[\`'][^\\n]+\\](,|\\}\\);)\\n`));
    expect(html).toContain("trWallMove(base.rooms||[],base.openings||[],stk&&stk.ext?Object.assign({},mw,stk.ext):mw,d,lim,TR_WALL_NEAR,outline)");
  });
});

describe("Z63 · прилипание стены к линии соседней (владелец TG 7124)", () => {
  // слева A (y 0–200) и D (200–400) делит стена y=200; справа B (0–230) и E (230–400) делит стена y=230 — на 30 см ниже, уступ
  const mk = (id: string, x: number, y: number, w: number, d: number) => ({ id, bbox: { x, y, w, d }, contour: [[x, y], [x + w, y], [x + w, y + d], [x, y + d]] });
  const rooms = [mk("A", 0, 0, 300, 200), mk("D", 0, 200, 300, 200), mk("B", 300, 0, 300, 230), mk("E", 300, 230, 300, 170)];
  const lim = { wall_gap_cm: 10, snap_wall_cm: 50 };
  const wall = L.trWallFrom(rooms, { a: [0, 200], u: [1, 0], L: 300 }, 12);
  const stick = (raw: number) => L.trWallStick(rooms, wall, raw, lim, 12);
  it("9 см до линии соседней — встаёт ровно на неё (+30), 11 см — нет", () => {
    expect(wall.pos).toBe(200);
    expect(stick(21)).toMatchObject({ d: 30, pos: 230, dist: 9 });   // линия 221 → до 230 девять см
    expect(stick(19)).toBeNull();                                    // 219 → до 230 одиннадцать см
    expect(stick(39)).toMatchObject({ d: 30, dist: 9 });             // и с другой стороны линии
    expect(stick(41)).toBeNull();
  });
  it("держится: от 21 до 39 см по пальцу стена на линии, дальше 10 см — отпускает (отрыв)", () => {
    for (const raw of [21, 25, 30, 35, 39]) expect(stick(raw)?.d, String(raw)).toBe(30);
    for (const raw of [0, 5, 15, 19, 41, 60]) expect(stick(raw), String(raw)).toBeNull();
  });
  it("после прилипания уступа нет: комнаты слева кончаются на линии 230, как справа", () => {
    const r = L.trWallMove(rooms, [], wall, stick(22).d, { side_min_cm: 50, wall_gap_cm: 10, rect_tol: 0.03, snap_cm: 5 }, 45);
    expect(r.ok).toBe(true);
    const bb = Object.fromEntries(r.rooms.map((x: { id: string; bbox: { y: number; d: number } }) => [x.id, x.bbox]));
    expect(bb.A.y + bb.A.d).toBe(230);
    expect(bb.D.y).toBe(230);
  });
  it("своя прежняя линия и двойник в толщине стены не липнут: у целой стены 5 см — это 5 см", () => {
    expect(stick(5)).toBeNull();
    const thick = [mk("A", 0, 0, 300, 200), mk("D", 0, 206, 300, 194)];   // зазор 6 см — толщина той же стены
    const w2 = L.trWallFrom(thick, { a: [0, 200], u: [1, 0], L: 300 }, 12);
    expect(L.trWallStick(thick, w2, 7, lim, 12)).toBeNull();
  });
  it("кусок: за куском стена идёт дальше по той же линии — возврат к ней (≤ 10 см) липнет, 11 см — нет", () => {
    const a = rooms[0]!, piece = { ...wall, lo: 100, hi: 200, piece: true, edges: wall.edges.filter((m: { room: string }) => m.room === "A") };
    expect(a.contour.length).toBe(4);
    expect(L.trWallStick(rooms, piece, 9, lim, 12)).toMatchObject({ d: 0, pos: 200 });
    expect(L.trWallStick(rooms, piece, 11, lim, 12)).toBeNull();
  });
  it("после отпускания нет ступеньки у стыка: кусок Ванной (580–652) встаёт на линию Спальни, ниша 652–681,5 у Прихожей не остаётся (живой лист сотни v17)", () => {
    const poly = (id: string, c: number[][]) => { const xs = c.map((p) => p[0]!), ys = c.map((p) => p[1]!); const x = Math.min(...xs), y = Math.min(...ys); return { id, contour: c, bbox: { x, y, w: Math.max(...xs) - x, d: Math.max(...ys) - y } }; };
    const live = [
      poly("r0", [[163, 643.5], [681.5, 643.5], [681.5, 836], [306.4, 836], [218, 924.4], [218, 1118.5], [15, 1118.5], [15, 830], [112, 830], [163, 741]]),
      poly("r4", [[681.5, 72], [993, 72], [993, 807], [681.5, 807]]),
      poly("r5", [[480, 836], [652, 836], [652, 1118.5], [480, 1118.5]]),
      poly("r6", [[218, 924.4], [306.4, 836], [480, 836], [480, 1118.5], [218, 1118.5]]),
    ];
    const door = { kind: "door", c: [545, 836], widthCm: 70 };
    const pc = L.trWallPiece(live, [door], { a: [480, 836], u: [1, 0], L: 172 }, [616, 836], 45, 12);
    expect(pc).toMatchObject({ axis: "y", lo: 580, hi: 652 });
    const st = L.trWallStick(live, pc.wall, -20, lim, 12);                      // палец у линии 807, до неё 9 см
    expect(st).toMatchObject({ d: -29, pos: 807, ext: { lo: 580, hi: 681.5 } }); // кусок продлён до начала линии Спальни (681,5)
    const r = L.trWallMove(live, [door], { ...pc.wall, ...st.ext }, st.d, { side_min_cm: 50, wall_gap_cm: 10, rect_tol: 0.03, snap_cm: 5 }, 45);
    expect(r.ok).toBe(true);
    const c = Object.fromEntries(r.rooms.map((x: { id: string; contour: [number, number][] }) => [x.id, x.contour]));
    expect(c.r0).toContainEqual([681.5, 807]);                                   // правый край Прихожей кончается ровно в углу Спальни
    expect(c.r0.some((p: [number, number]) => p[1] === 836 && p[0] > 580 && p[0] <= 681.5)).toBe(false);   // ниши на старой линии 836 нет
    expect(c.r0.some((p: [number, number]) => p[0] > 652 && p[0] < 681.5)).toBe(false);
    expect(c.r5.filter((p: [number, number]) => p[0] >= 580 && p[0] <= 652).every((p: [number, number]) => p[1] === 807 || p[1] === 1118.5 || p[1] === 836)).toBe(true);
    // без продления (как было) — ниша 29,5 × 29 осталась бы: контрольный минус
    const r0 = L.trWallMove(live, [door], pc.wall, st.d, { side_min_cm: 50, wall_gap_cm: 10, rect_tol: 0.03, snap_cm: 5 }, 45);
    expect(r0.rooms.find((x: { id: string }) => x.id === "r0").contour).toContainEqual([652, 836]);
  });
  it("продление не нужно: у соседа линия начинается внутри куска или щель шире 50 см — ext нет", () => {
    expect(stick(22)?.ext).toBeUndefined();   // фикстура A/D | B/E: линия соседа перекрывает кусок целиком
  });
  it("страница: берёт пальцем (не округлением), контур главнее, подсказка — тонкая линия #B06A4A и кольцо, подпись только «ровно»", () => {
    expect(html).toContain("trWallStick(base.rooms||[],troWallOf(W),c[k]-W.wall.pos,");
    expect(html).toContain("stk&&stk.ext?Object.assign({},mw,stk.ext):mw");
    expect(html).toContain("if(hit)stk=null;");
    expect(html).toContain("data-tr-stick-line");
    expect(html).toContain("'#B06A4A'");
    expect(html).toContain("'data-tr-stick':'1'");
    expect(html).toContain("W.stick?(TR_EN()?'flush':'ровно')");
    expect(html).not.toContain("на линии стены ниже");
  });
});

describe("П2 · стена не выходит за внешний контур квартиры (владелец TG 6763/6764)", () => {
  const rooms = PANEL.rooms, lim = { side_min_cm: 50, wall_gap_cm: 10, snap_cm: 5 }, tol = 12, near = 45;
  const wallOf = (a: Pt, u: Pt, Ln: number, rs: unknown[] = rooms) => L.trWallFrom(rs, { a, u, L: Ln }, tol);
  const reach = (w: unknown, rs: unknown[] = rooms) => L.trWallReach(rs, w, 10, 5, 5000);
  it("Z64: наружная стена — сама часть контура: наружу идёт вместе с ним (предела нет), внутрь — свободно", () => {
    const top = wallOf([11, 11], [1, 0], 626), left = wallOf([11, 11], [0, 1], 233);   // верхняя и левая стены «Комнаты 1»
    expect(reach(top).min).toBeLessThan(-1000);    // y < 11 — наружу можно
    expect(reach(top).max).toBeGreaterThan(300);
    expect(reach(left).min).toBeLessThan(-1000);   // x < 11
    const right = wallOf([637, 11], [0, 1], 233), bottom = wallOf([11, 860], [1, 0], 626, rooms.slice(2));
    expect(reach(right).max).toBeGreaterThan(1000);   // x > 637
    expect(reach(bottom).max).toBeGreaterThan(1000);  // y > 860
  });
  it("внутренняя стена идёт до внешнего контура и упирается в него с обеих сторон", () => {
    const mid = wallOf([11, 244], [1, 0], 626), r = reach(mid);
    expect(r.min).toBe(-230);                      // 244 − 230 = 14 ≥ 11; следующий шаг (9) уже снаружи
    expect(r.max).toBe(615);                       // 244 + 615 = 859 ≤ 860
  });
  it("трогать «выступ» нельзя: Г-образная квартира — стена не уходит в пустой угол", () => {
    const Lr = [
      { id: "a", bbox: { x: 0, y: 0, w: 400, d: 200 }, contour: [[0, 0], [400, 0], [400, 200], [0, 200]] },
      { id: "b", bbox: { x: 0, y: 200, w: 200, d: 200 }, contour: [[0, 200], [200, 200], [200, 400], [0, 400]] }];
    const w = wallOf([200, 200], [0, 1], 200, Lr);
    expect(reach(w, Lr).max).toBe(0);              // справа от «b» пусто
    expect(reach(w, Lr).min).toBe(-200);           // влево — до левой стены квартиры
    expect(L.trWallMove(Lr, [], w, 5, lim, near, Lr)).toMatchObject({ ok: false, reason: "outer" });
  });
  it("щель между комнатами (толщина общей стены) — не граница", () => {
    const Gp = [
      { id: "a", bbox: { x: 0, y: 0, w: 100, d: 200 }, contour: [[0, 0], [100, 0], [100, 200], [0, 200]] },
      { id: "b", bbox: { x: 110, y: 0, w: 100, d: 200 }, contour: [[110, 0], [210, 0], [210, 200], [110, 200]] }];
    expect(reach(wallOf([100, 0], [0, 1], 200, Gp), Gp).max).toBe(110);   // сквозь щель до правой стены квартиры (210)
  });
  it("trWallMove: внешняя стена наружу на 1 м — можно, комната растёт; внутрь — можно (Z64)", () => {
    const top = wallOf([11, 11], [1, 0], 626), o = L.trWallMove(rooms, [], top, -100, lim, near, rooms);
    expect(o.ok).toBe(true);
    const a = o.areas.find((x: { id: string }) => x.id === "other-1");
    expect(a.after).toBeGreaterThan(a.before);     // 14,59 → 20,85
    expect(L.trWallMove(rooms, [], top, 50, lim, near, rooms).ok).toBe(true);
    expect(L.trWallMove(rooms, [], top, 0, lim, near, rooms).ok).toBe(true);
    expect(L.trWallMove(rooms, [], top, 50, lim, near, rooms).ok).toBe(true);
    expect(L.trWallMove(rooms, [], top, -50, lim, near).ok).toBe(true);          // контур не передан — прежнее поведение
  });
  it("кусок стены и концевая стена: те же пределы", () => {
    const edge = { a: [11, 11] as Pt, u: [1, 0] as Pt, L: 626 };
    const pc = L.trWallPiece(rooms, [], edge, [300, 11], near, tol);
    expect(reach(pc.wall).min).toBeLessThan(-1000);   // Z64: кусок наружной стены наружу идёт
    const ew = L.trWallEndWall(rooms, pc, 0, tol);  // стена в углу на левом конце куска — левая наружная
    expect(reach(ew).min).toBeLessThan(-1000);
  });
  it("Z64: внутренняя стена наружу за контур — нельзя (упёрлась), у уступа ближе 10 см — прилипает, не ошибка", () => {
    const mid = wallOf([11, 244], [1, 0], 626);
    expect(L.trWallMove(rooms, [], mid, 700, lim, near, rooms)).toMatchObject({ ok: false, reason: "outer" });
    expect(L.trWallMove(rooms, [], mid, -300, lim, near, rooms)).toMatchObject({ ok: false, reason: "outer" });
    // «Балкон» с уступом 11 см у правого края (как на листе владельца): стена идёт внутрь на 5 см — уступ схлопывается, стена встаёт на его линию
    const bal = { id: "b", bbox: { x: 402, y: 1022, w: 449, d: 150 }, contour: [[402, 1022], [851, 1022], [851, 1161], [851, 1172], [402, 1172], [402, 1036]] };
    const Bs = [bal], w = wallOf([851, 1172], [-1, 0], 449, Bs), r = L.trWallMove(Bs, [], w, -5, lim, near, Bs);
    expect(r.ok).toBe(true);
    expect(r.delta).toBeCloseTo(-11, 1);           // ребро 11 см сузилось бы до 6 < 10 → прилипла к линии, уступ исчез
    expect(r.rooms[0].contour.length).toBe(4);     // уступ пропал (и лишняя вершина на прямой) — прямоугольник
    expect(L.trWallMove(Bs, [], w, -100, lim, near, Bs).ok).toBe(true);   // внутрь на метр — можно
  });
  it("Z64 · К12: стена x=150, к которой «Балкон» примыкает лишь частью длины, наружу по-прежнему упирается в контур", () => {
    const fx = JSON.parse(readFileSync("tests/fixtures/trial-k12-stena-result.json", "utf8")) as { panels: { rooms: { id: string; bbox: { x: number; y: number; w: number; d: number } }[] }[] };
    const Rs = fx.panels[0]!.rooms;
    const w = L.trWallFrom(Rs, { a: [150, 100], u: [0, 1], L: 50 }, tol);
    expect(reach(w, Rs).min).toBe(0);
    for (const d of [-20, -40, -100]) expect(L.trWallMove(Rs, [], w, d, lim, near, Rs)).toMatchObject({ ok: false, reason: "outer" });
  });
  it("страница: тяга упирается в контур — подсказка RU/EN, прочитанный план как контур", () => {
    expect(html).toContain("trWallReach(outline,W.wall,TRED.wall_gap_cm,TRED.snap_cm,TRED.side_max_cm)");
    expect(html).toContain("(D.trial||{}).panels||[]).find(p=>p&&p.id===W.panel)");
    expect(html).toMatch(/\n  wall_outer:\[[`'][^\n]+,[`'][^\n]+\],\n/);
  });
});

// S4: тяга стены сохраняется на сервере — страница считает площадь той же формулой, что сервер (`room-contour.ts:contourAreaM2`, `room_edits.area_m2`)
describe("S4 · контур комнаты: одна площадь на окне, плане и туре", () => {
  const k = PANEL.rooms.find((r) => r.id === "kitchen-1")!;
  const rooms = PANEL.rooms;
  const lim = { side_min_cm: 50, wall_gap_cm: 10, rect_tol: 0.03 };
  it("trAreaOf: прямоугольник — Ш × Д до сотых, Г-образная — площадь контура (те же числа, что у сервера: 20,98 и 13,95)", () => {
    expect(L.trAreaOf([[0, 0], [380, 0], [380, 552], [0, 552]], 380, 552)).toBe(20.98);
    const lk: Pt[] = [[0, 500], [626, 500], [626, 650], [300, 650], [300, 802], [0, 802]];
    expect(L.trContourArea(lk)).toBe(13.95);
    expect(L.trBoxOf(lk)).toEqual({ x: 0, y: 500, w: 626, d: 302 });
    expect(L.trAreaOf(null, 380, 552)).toBe(20.98);                                    // контура нет — Ш × Д
    // форма — свойство контура: прямоугольный при заявленных сторонах, что не совпадают с его охватом, — всё равно Ш × Д (как `room_edits.area_m2`)
    expect(L.trAreaOf([[600, 0], [1000, 0], [1000, 350], [600, 350]], 358, 364)).toBe(13.03);
    expect(L.trAreaOf(lk, 700, 400)).toBe(13.95);
    expect(L.trContourArea([[0, 0], [400, 0], [400, 295], [395, 300], [0, 300]])).toBe(12);   // скос ≤ 3 % — всё ещё прямоугольник
  });
  it("trRoomScale: Г-образная Кухня +10 % по сторонам — площадь контура × 1,21, не Ш × Д охвата", () => {
    const t = L.trRoomScale(k, k.bbox.w * 1.1, k.bbox.d * 1.1);
    expect(t.room.areaM2).toBe(L.trContourArea(t.room.contour));
    expect(t.room.areaM2).not.toBe(L.trAreaWL((k.bbox.w * 1.1) / 100, (k.bbox.d * 1.1) / 100));
  });
  it("trAreaMoved: подпись листа (19,1) меньше контура (21,19) — после тяги стены она меняется на изменение контура, а не прыгает на площадь контура (тур p4, как room_edits._contoured)", () => {
    const old: Pt[] = [[0, 0], [500, 0], [500, 400], [0, 400]];
    const pulled: Pt[] = [[0, 0], [515, 0], [515, 400], [0, 400]];
    expect(L.trAreaMoved({ areaM2: 16, contour: old }, pulled)).toBe(16.6);
    expect(L.trAreaMoved({ areaM2: 20, contour: old }, pulled)).toBe(20.6);            // подпись = контуру — как раньше
    expect(L.trAreaMoved({ areaM2: 16 }, pulled)).toBe(20.6);                          // старого контура нет — площадь контура
  });
  it("trApplyContours: сохранённый контур ложится на комнату (охват и площадь по нему), остальные — те же объекты; без контуров — та же панель", () => {
    const c: Pt[] = [[11, 244], [687, 244], [687, 558], [11, 558]];
    const p = L.trApplyContours(PANEL, { living: c });
    expect(p.rooms[1]).toMatchObject({ contour: c, bbox: { x: 11, y: 244, w: 676, d: 314 }, areaM2: 21.23, contoured: true });
    expect(p.rooms[0]).toBe(PANEL.rooms[0]);
    expect(L.trApplyContours(PANEL, {})).toBe(PANEL);
    expect(L.trApplyContours(PANEL, { living: [[0, 0], [1, 1]] })).toBe(PANEL);        // не контур — не трогаем
  });
  it("trWallMove: проём, что на новом месте не влезает, — отказ opening с номером проёма (молча не теряем); влезает — едет со стеной", () => {
    const edgeX = { a: [429, 860] as Pt, u: [0, -1] as Pt, L: 185 };                    // стена Санузела со стороны Кухни, x = 429
    const w = L.trWallFrom(rooms, edgeX, 12);
    const door = { kind: "door", c: [429, 770], widthCm: 76, exterior: false };         // дверь на самой стене
    expect(L.trWallMove(rooms, [door], w, 25, lim, 45)).toMatchObject({ ok: true, moves: [{ i: 0, c: [454, 770] }], off: [] });
    // верх Санузела (y = 675) на +100: боковые стены Санузела и Кухни становятся по 85 см, дверь Санузла (77 см, центр y = 803,5) на них уже не влезает
    const top = L.trWallFrom(rooms, { a: [224, 675] as Pt, u: [1, 0] as Pt, L: 205 }, 12);
    expect(L.trWallMove(rooms, PANEL.openings, top, 100, lim, 45)).toMatchObject({ ok: false, reason: "opening", off: [6] });
    expect(L.trWallMove(rooms, PANEL.openings, top, 30, lim, 45).ok).toBe(true);          // на +30 боковая стена 155 см — дверь на месте
    expect(L.trWallMove(rooms, [], top, 100, lim, 45).ok).toBe(true);                      // нет проёмов — нечему не влезть
  });
  it("tredFit: проём целиком в пределах ребра — да; вылез за край или ребро короче проёма — нет", () => {
    expect(L.tredFit(rooms, [124.5, 860], 87, 45)).toBe(true);
    expect(L.tredFit(rooms, [20, 860], 87, 45)).toBe(false);                             // сошёл с конца стены (x от 11)
    expect(L.tredFit(rooms, [300, 100], 87, 3)).toBe(false);                             // стены рядом нет
  });
  it("запасные пределы страницы (TRED_DEF) = plan-editor.json, в том числе контур и допуск прямоугольника", () => {
    for (const key of ["side_min_cm", "side_max_cm", "wall_gap_cm", "snap_cm", "contour_max_vertices", "rect_tol"] as const) expect(L.TRED_DEF?.[key], key).toBe(PLAN_EDITOR[key]);
  });
});

describe("Р5 · вид проёма и пределы ширины", () => {
  const lim = (win: Record<string, unknown> = {}) => load({ __TOUR_EDITOR: { ...editorLimits(), ...win } });
  it("дверь 45–160 из plan-editor.json: 170 и 44 — отказ door_width; границы — можно", () => {
    const P = lim();
    expect(P.trOpeningCheck("door", 170, 400, P.TRED)).toEqual({ ok: false, why: "door_width" });
    expect(P.trOpeningCheck("door", 44, 400, P.TRED)).toEqual({ ok: false, why: "door_width" });
    expect(P.trOpeningCheck("door", PLAN_EDITOR.door_min_cm, 400, P.TRED).ok).toBe(true);
    expect(P.trOpeningCheck("door", PLAN_EDITOR.door_max_cm, 400, P.TRED).ok).toBe(true);
  });
  it("предел берётся из файла, а не вшит: файл поменяли (door_max 140) — 150 уже отказ, и число в подсказке другое", () => {
    const P = lim({ door_max_cm: 140 });
    expect(P.trOpeningCheck("door", 150, 400, P.TRED).ok).toBe(false);
    expect(P.TRE_TXT.door_width[0]).toContain("140");
    expect(lim().TRE_TXT.door_width[0]).toContain(String(PLAN_EDITOR.door_max_cm));
  });
  it("подсказка двери: числа пределов, предлагает проём; RU и EN", () => {
    const [ru, en] = lim().TRE_TXT.door_width as string[];
    expect(ru).toMatch(/45.*160/); expect(ru).toMatch(/проём/); expect(en).toMatch(/45.*160/); expect(en).toMatch(/opening/);
  });
  it("окно и проём — общие 30–600 и не шире стены (дверь шире 160 как проём — можно)", () => {
    const P = lim();
    expect(P.trOpeningCheck("window", 600, 800, P.TRED).ok).toBe(true);
    expect(P.trOpeningCheck("window", 29, 800, P.TRED)).toEqual({ ok: false, why: "open_width" });
    expect(P.trOpeningCheck("opening", 601, 900, P.TRED)).toEqual({ ok: false, why: "open_width" });
    expect(P.trOpeningCheck("opening", 170, 400, P.TRED).ok).toBe(true);
    expect(P.trOpeningCheck("window", 200, 150, P.TRED)).toEqual({ ok: false, why: "wall_short" });
    expect(P.trOpeningCheck("door", 80, 70, P.TRED)).toEqual({ ok: false, why: "wall_short" });
  });
  it("стандартная ширина нового: дверь 80, окно 120, проём 80 (было 90, Z44 К8), не шире стены", () => {
    const P = lim();
    expect([P.trOpeningStd("door", 400, P.TRED), P.trOpeningStd("window", 400, P.TRED), P.trOpeningStd("opening", 400, P.TRED)]).toEqual([80, 120, 80]);
    expect(P.trOpeningStd("window", 100, P.TRED)).toBe(100);
  });
  it("страница: чип «Проём», вид уходит на сервер как есть, пределы до отправки, TRO_W из TRED", () => {
    expect(html).toContain("chip('opening'");
    expect(html).toContain("kind:op.kind, c:tcfUnmap(");
    expect(html).not.toContain("kind:op.kind==='window'?'window':'door'");
    expect(html).toContain("const TRO_W={door:TRED.door_default_cm, window:TRED.window_default_cm, opening:TRED.opening_default_cm}");
    expect(html).toContain("trOpeningCheck('door',Math.round(w),L,TRED)");
  });
});

describe("Р6 · оранжевые «Добавить окно / дверь / проём» под планом", () => {
  const src = cut("const TRO_ADD_TXT=", "function troAdd(kind)");
  function bar(over: { en?: boolean; can?: boolean; panels?: number; add?: string; busy?: boolean } = {}) {
    const f = new Function("TRIAL", "trCanEdit", "troPanels", "TR_EN", "TRO", `${src};return troAddHtml;`)(
      () => true, () => over.can !== false, () => Array(over.panels ?? 1).fill({}), () => !!over.en, { add: over.add ?? "", busy: !!over.busy });
    return f() as string;
  }
  it("три кнопки .btn.cta в порядке окно · дверь · проём, подписи RU и EN", () => {
    const ru = bar(), en = bar({ en: true });
    expect([...ru.matchAll(/class="btn cta"[^>]*data-tr-add="(\w+)"[^>]*>([^<]+)</g)].map((m) => [m[1], m[2]])).toEqual([
      ["window", "Добавить окно"], ["door", "Добавить дверь"], ["opening", "Добавить проём"]]);
    expect([...en.matchAll(/data-tr-add="\w+"[^>]*>([^<]+)</g)].map((m) => m[1])).toEqual(["Add window", "Add door", "Add opening"]);
  });
  it("нет права править или нет плана — кнопок нет; идёт сохранение — выключены; режим вставки — нажатая кнопка", () => {
    expect(bar({ can: false })).toBe("");
    expect(bar({ panels: 0 })).toBe("");
    expect(bar({ busy: true })).toContain("disabled");
    expect(bar({ add: "door" })).toMatch(/data-tr-add="door" aria-pressed="true"/);
    expect(bar()).not.toContain('aria-pressed="true"');
  });
  it("страница: кнопки вставлены под svg плана, щелчок по стене ставит проём стандартной ширины и берёт его в руку, Esc выходит, на телефоне ≥ 44 px", () => {
    const i = html.indexOf("else box.appendChild(svg);\n  if(TRIAL())box.insertAdjacentHTML('beforeend',troAddHtml());");
    expect(i).toBeGreaterThan(0);
    expect(html).toContain("troKind(kind);");
    expect(html).toContain("troGrab(s,e,TRO.ops[id],'m',true)");
    expect(html).toContain("e.key==='Escape'&&TRO.add");
    expect(html).toMatch(/\.tr-add \.btn\{[^}]*min-height:44px/);
    expect(html).not.toContain("data-tr-add-hover");                  // Z44 К8 (владелец TG 6461–6464): стены в режиме вставки не подсвечиваем
    expect(html).not.toContain("function troHover(");
  });
});

// ПРИЁМКА, ЦИКЛ 1 (менеджер, кадры 05/08/01): окно правки не меняет площадь «за спиной» · подпись тяги стены не на имени комнаты · кадр без сдвига
const tcfLabel = (() => {
  const src = cut("function tcfLabel(id,title,a0){", "// Главная:");
  return (TCF: Record<string, unknown>, id: string, a0: number, area: Record<string, number> = {}): { title: string; a: number } =>
    src ? (new Function("TCF", "TRG", "TCF_AREA", "trAreaWL", "tcfKidOf", `${src};return tcfLabel;`)(TCF, { ov: null }, area, L.trAreaWL, () => null) as (i: string, t: string, a: number) => { title: string; a: number })(id, "Кухня", a0) : { title: "", a: -1 };
})();
describe("Ц1 · окно правки открывается с показанной площадью", () => {
  const k = PANEL.rooms.find((r) => r.id === "kitchen-1")!;
  it("Кухня 10 м² в охвате 7 × 3,02: окно показывает 10, а не 21,14; комната не прямоугольная — стороны площадь не пересчитывают", () => {
    expect(L.trAreaWL(7, 3.02)).toBe(21.14);
    expect(L.trAreaOpen(10, 7, 3.02)).toEqual({ area: 10, rect: false });
    const real = L.trAreaOpen(k.areaM2, k.bbox.w / 100, k.bbox.d / 100);
    expect(real).toEqual({ area: 10, rect: false });
  });
  it("прямоугольная (площадь контура = Ш × Д в пределах 3 %) — площадь как на плане, пересчёт сторонами разрешён; нет площади — Ш × Д", () => {
    expect(L.trAreaOpen(19.66, 6.26, 3.14)).toEqual({ area: 19.66, rect: true });
    expect(L.trAreaOpen(20.2, 6.26, 3.14)).toEqual({ area: 20.2, rect: true });      // 2,7 % — ещё прямоугольная
    expect(L.trAreaOpen(21, 6.26, 3.14).rect).toBe(false);                             // 6,4 %
    expect(L.trAreaOpen(0, 3.8, 5.52)).toEqual({ area: 20.98, rect: true });
  });
  it("открыть и сохранить без правок: стороны в пределах 10 см от построенных → в черновике размеров нет, площадь на плане прежняя (10)", () => {
    const wCm = Math.round(7 * 100), dCm = Math.round(3.02 * 100);
    expect(L.trDimsDraft(wCm, dCm, { w: 700.4, d: 301.7 })).toEqual({ w: 0, d: 0 });
    const dd = L.trDimsDraft(wCm, dCm, { w: 700.4, d: 301.7 });
    expect(tcfLabel({ rooms: { "kitchen-1": { name: "Кухня 2", w: dd.w, d: dd.d } } }, "kitchen-1", 10).a).toBe(10);
    // человек сдвинул сторону (3,8 вместо 3,02) — размеры в правке есть, площадь Ш × Д
    const ch = L.trDimsDraft(700, 380, { w: 700.4, d: 301.7 });
    expect(ch).toEqual({ w: 700, d: 380 });
    expect(tcfLabel({ rooms: { "kitchen-1": { name: "Кухня", w: ch.w, d: ch.d } } }, "kitchen-1", 10).a).toBe(26.6);
    // ровно на пороге (10 см) — уже правка
    expect(L.trDimsDraft(710.5, 301.7, { w: 700.4, d: 301.7 }).w).toBe(710.5);
  });
  it("страница: окно берёт площадь плана (tcfLabel), Ш × Д только у прямоугольной после правки стороны, подсказка про контур RU и EN, плитка «Подтвердить» не показывает 0 × 0", () => {
    expect(html).toContain("const AO=trAreaOpen(tcfLabel(id,title,+hr.areaM2||0).a,W1,L1,TRED.rect_tol);");
    expect(html).toContain("AO.rect?trAreaWL(w,l):AO.area");
    expect(html).toContain("Комната не прямоугольная: площадь считаем по контуру");
    expect(html).toContain("The room isn’t rectangular: we take the area from its outline");
    expect(html).toContain("const w=(d&&d.w>0?d.w:pr.w)/100, l=(d&&d.d>0?d.d:pr.d)/100");
  });
});
describe("Ц1 · подпись тяги стены и кадр без сдвига", () => {
  it("подпись у ручки сбоку (начало слева от текста, над линией у горизонтальной стены), а не по центру на имени комнаты", () => {
    const i = html.indexOf("data-tr-wall-lbl"), s = html.slice(Math.max(0, i - 420), i + 40);
    expect(s).toContain("'text-anchor':'start'");
    expect(s).toContain("x:h[0]+px*20");
    expect(s).toContain("hz?h[1]-px*14:h[1]+px*5");
    expect(s).not.toContain("h[1]+px*34");
  });
  it("у правого края схемы подпись переходит налево от ручки", () => {
    expect(html).toContain("tx.setAttribute('text-anchor','end'); tx.setAttribute('x',h[0]-px*20);");
  });
  it("страница не шире окна: у тела, шапки и плана нет фиксированной ширины больше вьюпорта (кадр 01 — снимок окна, не вырезка элемента)", () => {
    expect(html).not.toMatch(/#flatRooms\s*\{[^}]*min-width\s*:\s*\d{4,}px/);
    expect(html).not.toMatch(/\.tr-add\s*\{[^}]*(?:min-width|width)\s*:\s*\d{4,}px/);
  });
});

describe("П1 · кусок стены до ближайшего перехода (T-20261216-plan-pravka; владелец TG 5787/5812)", () => {
  const rooms = PANEL.rooms, ops = PANEL.openings, near = 45, tol = 12;
  const edgeY = { a: [11, 244] as Pt, u: [1, 0] as Pt, L: 626 };
  const piece = (e: { a: Pt; u: Pt; L: number }, p: Pt, o = ops) => L.trWallPiece(rooms, o, e, p, near, tol);
  it("общая стена с дверью: до двери и после неё — два разных куска; край куска — край двери, второй — угол", () => {
    const left = piece(edgeY, [40, 244]);
    expect([left.lo, left.hi]).toEqual([11, 65]);                  // дверь 104 ± 39 → от 65 до 143
    expect(left.ends).toEqual([{ type: "corner" }, { type: "opening", i: 4 }]);
    const right = piece(edgeY, [400, 244]);
    expect([right.lo, right.hi]).toEqual([143, 637]);
    expect(right.ends).toEqual([{ type: "opening", i: 4 }, { type: "corner" }]);
    expect(right.rooms.sort()).toEqual(["living", "other-1"]);
    expect(right.exterior).toBe(false);
  });
  it("нажали на саму дверь — это проём, не стена", () => {
    expect(piece(edgeY, [104, 244])).toEqual({ opening: 4 });
  });
  it("окно на наружной стене делит её на куски; наружная стена помечена `exterior` (её не удаляют)", () => {
    const e = { a: [637, 11] as Pt, u: [0, 1] as Pt, L: 233 };     // правая стена «Комнаты 1»: окно 105,5 ± 57,5 → 48…163
    const a = piece(e, [637, 30]), b = piece(e, [637, 200]);
    expect([a.lo, a.hi]).toEqual([11, 48]); expect([b.lo, b.hi]).toEqual([163, 244]);
    expect(a.exterior).toBe(true); expect(a.rooms).toEqual(["other-1"]);
    expect(piece(e, [637, 105])).toEqual({ opening: 0 });
  });
  it("проём (kind: opening) режет стену так же, как дверь и окно", () => {
    const o = [{ kind: "opening", c: [300, 244] as Pt, widthCm: 100, exterior: false }];
    const r = piece(edgeY, [500, 244], o);
    expect([r.lo, r.hi]).toEqual([350, 637]);
    expect(piece(edgeY, [100, 244], o).hi).toBe(250);
  });
  it("T-стык: перегородка, примыкающая к стене, — «угол»; кусок кончается на ней", () => {
    const rs = [
      { id: "a", bbox: { x: 0, y: 0, w: 200, d: 100 }, contour: [[0, 0], [200, 0], [200, 100], [0, 100]] },
      { id: "b", bbox: { x: 0, y: 100, w: 100, d: 100 }, contour: [[0, 100], [100, 100], [100, 200], [0, 200]] },
      { id: "c", bbox: { x: 100, y: 100, w: 100, d: 100 }, contour: [[100, 100], [200, 100], [200, 200], [100, 200]] },
    ];
    const e = { a: [0, 100] as Pt, u: [1, 0] as Pt, L: 200 };
    const l = L.trWallPiece(rs, [], e, [50, 100], near, tol), r = L.trWallPiece(rs, [], e, [150, 100], near, tol);
    expect([l.lo, l.hi]).toEqual([0, 100]); expect([r.lo, r.hi]).toEqual([100, 200]);
    expect(l.rooms.sort()).toEqual(["a", "b"]); expect(r.rooms.sort()).toEqual(["a", "c"]);
  });
  it("дверь на ПЕРПЕНДИКУЛЯРНОЙ стене у самого угла стену не режет (её центр ближе 45 см к линии, но она стоит на другом ребре)", () => {
    const rs = [
      { id: "a", bbox: { x: 0, y: 0, w: 200, d: 100 }, contour: [[0, 0], [200, 0], [200, 100], [0, 100]] },
      { id: "b", bbox: { x: 0, y: 100, w: 100, d: 100 }, contour: [[0, 100], [100, 100], [100, 200], [0, 200]] },
      { id: "c", bbox: { x: 100, y: 100, w: 100, d: 100 }, contour: [[100, 100], [200, 100], [200, 200], [100, 200]] },
    ];
    const door = [{ kind: "door", c: [100, 130] as Pt, widthCm: 60, exterior: false }];     // на стене x = 100, 30 см от угла (100, 100)
    const e = { a: [0, 100] as Pt, u: [1, 0] as Pt, L: 200 };
    const l = L.trWallPiece(rs, door, e, [50, 100], near, tol);
    expect([l.lo, l.hi]).toEqual([0, 100]);                          // край куска — угол, не «край двери» на 70
    expect(l.ends).toEqual([{ type: "corner" }, { type: "corner" }]);
    const own = [{ kind: "door", c: [150, 100] as Pt, widthCm: 60, exterior: false }];      // а своя дверь на этой стене режет, как раньше
    expect(L.trWallPiece(rs, own, e, [50, 100], near, tol).hi).toBe(100);
    expect(L.trWallPiece(rs, own, e, [190, 100], near, tol).lo).toBe(180);
  });
  it("косая стена — {skew}; без проёмов кусок = стена целиком", () => {
    expect(L.trWallPiece(rooms, [], { a: [0, 0], u: [0.6, 0.8], L: 100 }, [30, 40], near, tol).skew).toBe(true);
    const w = piece({ a: [429, 675] as Pt, u: [0, 1] as Pt, L: 185 }, [429, 760]);
    expect([w.axis, w.pos, w.lo, w.hi]).toEqual(["x", 429, 675, 860]);
  });
  it("сдвиг ЧАСТИ стены: за куском стена остаётся на месте, на границе — уступ; площадь меняется на длину куска × сдвиг", () => {
    const p = piece(edgeY, [400, 244], [] as typeof ops);          // без дверей: кусок = вся стена → тот же результат, что у целой
    const whole = L.trWallMove(rooms, [], L.trWallFrom(rooms, edgeY, tol), 50, { side_min_cm: 50, wall_gap_cm: 10 }, near);
    const same = L.trWallMove(rooms, [], p.wall, 50, { side_min_cm: 50, wall_gap_cm: 10 }, near);
    expect(same.rooms).toEqual(whole.rooms);
    // кусок 143…637 (после двери): левая часть стены (11…143) стоит
    const q = piece(edgeY, [400, 244]), lim = { side_min_cm: 50, wall_gap_cm: 10 };
    const r = L.trWallMove(rooms, ops, q.wall, 50, lim, near);
    expect(r.ok).toBe(true);
    const liv = r.rooms.find((x: { id: string }) => x.id === "living"), up = r.rooms.find((x: { id: string }) => x.id === "other-1");
    expect(up.contour).toEqual([[11, 11], [637, 11], [637, 294], [143, 294], [143, 244], [11, 244]]);
    expect(liv.contour).toEqual([[11, 244], [143, 244], [143, 294], [637, 294], [637, 558], [11, 558]]);
    const a = Object.fromEntries(r.areas.map((x: { id: string; before: number; after: number }) => [x.id, x]));
    expect(a["other-1"].after).toBeCloseTo(a["other-1"].before + 2.47, 1);   // 4,94 м × 0,5 м
    expect(a.living.after).toBeCloseTo(a.living.before - 2.47, 1);
    expect(r.moves).toEqual([]);                                     // дверь (104, 244) — вне куска, стоит
    expect(rooms[1]!.contour).toEqual(PANEL.rooms[1]!.contour);
  });
  it("тяга перпендикулярной стены у угла — это и есть «длиннее/короче» куска (`trWallEndWall`)", () => {
    const q = piece(edgeY, [400, 244]);                              // конец 637 — угол, там стена x = 637 («наружная»)
    const w = L.trWallEndWall(rooms, q, 1, tol);
    expect(w.axis).toBe("x"); expect(w.pos).toBe(637);
    expect(L.trWallEndWall(rooms, q, 0, tol)).toBeNull();            // на другом конце — дверь: тянут её край, не стену
  });
});

describe("П2 · страница: единая кнопка, кусок стены, «Удалить» с подтверждением (T-20261216-plan-pravka; владелец TG 5787/5812)", () => {
  it("кнопка входа — «Отредактировать планировку» RU/EN; на /try «как на этажах» её не прячут и полоса рисуется, когда подтверждать нечего", () => {
    expect(html).toContain("Отредактировать планировку','Edit the layout'");
    expect(html).not.toContain("'Окна и двери','Windows & doors'");
    expect(html).not.toMatch(/body\.tr-kak-etazhi :is\(\[data-tr-op="open"\]/);          // кнопку правки не скрывает стиль «как на этажах»
    // и полоса над планом строится даже когда подтверждать нечего или идёт пересчёт (trEditable шире trCanEdit). Вход в правку — «✎ Исправить» кадра 1/6
    // (Z35, совет 6, экраны согласованы владельцем TG 6281); у подтверждённого (кадр 7б) — «Правка плана» оболочки → ?staryj=1#plan → снова кадр 1 с «Исправить»
    expect(html).toContain("(trKakEtazhi()&&trEditable())");
    expect(cut("function trpBar(){", "async function trpCopy(b)")).toContain('data-tr-op="open"');
    expect(cut("const trpBack=", "function trpMark")).toContain("staryj");
  });
  it("нажатие на стену выделяет кусок (`troPieceSelect`), а не открывает выбор «Окно / Дверь / Проём»; нажатие рядом с проёмом выбирает проём", () => {
    expect(html).toContain("function troPieceSelect(w,p)");
    expect(html).toContain("if(pick==='wall'){troPieceSelect(w,p); troPieceGrabNow(e);} else flatPlan();");
    expect(html).toContain("if(pc.opening!=null){TRO.sel=");
  });
  it("ручки — прежние: середина — `troWallGrab`, конец у проёма — `troGrab` (край проёма), конец у угла — `troWallGrab` перпендикулярной стены; кнопок «Длиннее / Короче / Шире / Уже» нет", () => {
    const fn = cut("function troPieceEnd(", "// «Удалить» кусок стены");
    expect(fn).toContain("troGrab(s,e,op,h,true)");
    expect(fn).toContain("trWallEndWall(");
    expect(fn).toContain("troWallGrab(s,e)");
    expect(html).not.toMatch(/data-tr-op="(longer|shorter|wider|narrower)"/);
    expect(html).not.toMatch(/>(Длиннее|Короче|Шире|Уже)</);
  });
  it("«Удалить» — одна кнопка и с подтверждением: del → вопрос → «Да, удалить» убирает; наружную стену не убирают, длиннее 6 м — отказ", () => {
    expect(html).toContain("if(a==='del'){TRO.ask=true; flatPlan();}");
    expect(html).toContain("a==='delyes'");
    expect(html).toContain("else if(pcs||nws||rms)pop.innerHTML=delBtn;");                        // у выбранного куска в плашке одна «Удалить» (TG 5812), без «Окно / Дверь / Проём»
    expect(html).toContain("pop.style.transform='translateX(-50%)'");                              // плашка — прямо под элементом, по центру (владелец TG 7941)
    const shown = html.split("\n").filter((l) => /^\s*wall_(exterior|piece_long):|Кусок стены, |Нажмите на стену, дверь или окно|удалить этот кусок стены/.test(l)).join("\n");
    expect(shown.length).toBeGreaterThan(300);
    expect(shown).not.toMatch(/[—–]/);                                                     // длинного тире в новых подсказках и вопросах нет (владелец TG 5804)
    expect(html).toContain("data-tr-op=\"delno\"");
    const fn = cut("function troPieceDelete(){", "// «Сохранить»");
    expect(fn).toContain("pc.exterior");
    expect(fn).toContain("kind:'opening'");
    expect(fn).toContain("wall_piece_long");
    for (const k of ["wall_exterior", "wall_piece_long"]) expect(L.TRE_TXT[k] ?? html.includes(`${k}:[`)).toBeTruthy();
  });
  it("после правок окон и дверей кусок стены не двигают (как «Двигать стену»): сначала «Сохранить»", () => {
    expect(cut("if(h&&!slant&&d2(p,h)<=tol){", "TRO.wall=null; TRO.ask=false;}")).toContain("wall_after_ops");
  });
});

describe("пределы из plan-editor.json — один источник", () => {
  it("запасные значения страницы = файл правил", () => {
    for (const k of ["door_min_cm", "door_max_cm", "door_default_cm", "window_default_cm", "opening_default_cm", "door_bath_cm", "door_entry_cm", "snap_wall_cm"] as const) expect(L.TRED_DEF?.[k], k).toBe(PLAN_EDITOR[k]);
  });
  it("injectTour кладёт window.__TOUR_EDITOR из файла (только числа), tredLim берёт их поверх запасных", () => {
    const out = injectTour("<html><head></head><body></body></html>", "a".repeat(22), 1);
    const m = /window\.__TOUR_EDITOR=(\{.*\});/.exec(out);
    expect(m).not.toBeNull();
    expect(JSON.parse(m![1]!)).toEqual({ ...editorLimits(), bez_otkryvaniya: PLAN_EDITOR.bez_otkryvaniya });   // плюс одно слово — вид двери без стороны (T-20261208-16)
    expect(editorLimits().door_max_cm).toBe(PLAN_EDITOR.door_max_cm);
    expect(Object.keys(editorLimits()).some((k) => k.startsWith("_"))).toBe(false);
    expect(L.tredLim?.({ __TOUR_EDITOR: { door_max_cm: 170, _why: "x" } }).door_max_cm).toBe(170);
    expect(L.tredLim?.({}).door_max_cm).toBe(PLAN_EDITOR.door_max_cm);
  });
});

// Z65 · причина рядом с серой «Сохранить» (владелец TG 7153) и ни слова «не подтверждено» под комнатой (TG 7175)
describe("Z65 · почему «Сохранить» серая", () => {
  const code = cut("const troNwBad=", "const troNwSel=");
  const why = (TRO: unknown, n: number, en: boolean) => new Function("TRO", `${code}\nreturn troWhyDisabled(${n},${en});`)(TRO) as string;
  it("три причины по порядку: идёт сохранение, достройте стену, нечего сохранять; есть что сохранять — пусто", () => {
    expect(why({ busy: true, nw: null }, 0, false)).toBe("Идёт сохранение…");
    expect(why({ busy: false, nw: { ok: false, d: 1 } }, 3, false)).toBe("Достройте новую стену");
    expect(why({ busy: false, nw: null }, 0, false)).toBe("Нечего сохранять — подвиньте стену или дверь");
    expect(why({ busy: false, nw: null }, 2, false)).toBe("");
    expect(why({ busy: false, nw: null }, 0, true)).toBe("Nothing to save — move a wall or a door");
    expect(why({ busy: true, nw: null }, 0, true)).toBe("Saving…");
  });
  it("полоса «как на этажах» выводит причину, под комнатой «не подтверждено» нет", () => {
    expect(html).toContain("const why=troWhyDisabled(n,EN);");
    expect(html).toContain("data-tr-op-why");
    expect(html).not.toContain("T('не подтверждено'");
    expect(html).toContain("const tcfDraftOf=id=>");
    expect(html).toContain("trEditable()&&!tcfDraftOf(br.id)&&trEdited(br.id)");
  });
});

describe("Z52 · «+ Стена»: подпись площади не перехватывает старт стены", () => {
  it("пока включён режим «Стена» (nwMode или идущая стена), нажатие и клик у подписи площади отдаются стене", () => {
    expect(html).toContain("const areaYield=()=>!!(typeof TRO!=='undefined'&&TRO.on&&troNwOn()&&(TRO.nwMode||TRO.nw));");
    expect(html).toContain("const go=e=>{if(areaYield())return false; const g=AREA_GEST; AREA_GEST=null;");
    expect(html).toContain("if(areaOn()&&!areaYield()&&areaAt(svg,e))return; e.preventDefault(); troDown(svg,e);");
  });
  it("второй жест «щелчок — начало, щелчок — конец»: одно нажатие без движения ждёт конец, второе нажатие ставит конец, мышь ведёт линию", () => {
    expect(html).toContain("if(nw.fresh){nw.fresh=false; nw.wait=true;");
    expect(html).toContain("if(TRO.nw&&TRO.nw.wait){");
    expect(html).toContain("nw.wait=false; nw.d=troNwAim(svg,e,nw);");
    expect(html).toContain("svg.addEventListener('pointermove',e=>troNwHover(svg,e));");
    expect(html).toContain("spots.some(");
  });
});
