import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";
import { editorLimits } from "@/lib/trial/tour-page";

// Z44 К8 · РУЧНАЯ ПРАВКА: инструмент → щелчок → проём встал сразу стандартной ширины (стены не подсвечиваем) · прилипание конца стены ≤ 50 см · ручки ↔.
// Слова владельца TG 6461–6464. Тест гоняет настоящий код `index.html` (блок `TRED PURE`) на заглушках; числа — из `tools/scout/rules/plan-editor.json`.
const html = readFileSync(process.env.REDAKTOR_PAGE || "tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const head = cut("const TRE_TXT={", "const TRE_KEY=");
const NAMES = ["TRED_DEF", "TRED", "tredLim", "trOpeningStd", "trOpeningCtx", "trOpeningCheck", "trEndSnap", "trWallFrom", "trWallPiece", "trWallEndWall", "trWallMove"];
function load(win: Record<string, unknown> = {}) {
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  if (!head) return {} as Record<string, any>;
  const body = `${head}\n;return {${NAMES.map((n) => `${n}: typeof ${n}==='undefined'?undefined:${n}`).join(",")}};`;
  // eslint-disable-next-line @typescript-eslint/no-explicit-any
  return new Function("window", body)(win) as Record<string, any>;
}
const P = load({ __TOUR_EDITOR: editorLimits() });
type Pt = [number, number];
const rect = (x0: number, y0: number, x1: number, y1: number): Pt[] => [[x0, y0], [x1, y0], [x1, y1], [x0, y1]];
const room = (id: string, name: string, x0: number, y0: number, x1: number, y1: number) =>
  ({ id, name, bbox: { x: x0, y: y0, w: x1 - x0, d: y1 - y0 }, contour: rect(x0, y0, x1, y1) });
const WET = /ванн|туалет|сануз|с\/у|уборн|душев|bath|toilet|shower/i;

describe("К8 · числа из plan-editor.json — один источник для страницы и сервера", () => {
  it("проём 80, дверь санузла 70, входная 90, прилипание 50; запасные значения страницы = файл", () => {
    expect([PLAN_EDITOR.opening_default_cm, PLAN_EDITOR.door_bath_cm, PLAN_EDITOR.door_entry_cm, PLAN_EDITOR.snap_wall_cm]).toEqual([80, 70, 90, 50]);
    for (const k of ["opening_default_cm", "door_bath_cm", "door_entry_cm", "snap_wall_cm"] as const) {
      expect(P.TRED_DEF?.[k], k).toBe(PLAN_EDITOR[k]);
      expect(P.TRED?.[k], k).toBe(PLAN_EDITOR[k]);
      expect(String((PLAN_EDITOR as Record<string, unknown>)[`_${k}`] ?? "").length, k).toBeGreaterThan(30);
    }
  });
  it("70 и 90 — в границах двери 45–160, которые держит сервер (422 `door_width` остаётся)", () => {
    for (const w of [PLAN_EDITOR.door_bath_cm, PLAN_EDITOR.door_entry_cm]) {
      expect(P.trOpeningCheck("door", w, 400, P.TRED)).toEqual({ ok: true, why: "" });
    }
    expect(P.trOpeningCheck("door", 44, 400, P.TRED)).toEqual({ ok: false, why: "door_width" });
    expect(P.trOpeningCheck("door", 161, 400, P.TRED)).toEqual({ ok: false, why: "door_width" });
  });
});

describe("К8 · ширина нового проёма по месту (`trOpeningCtx` + `trOpeningStd`)", () => {
  const rooms = [
    room("bath", "Санузел", 0, 0, 170, 160), room("hall", "Прихожая", 170, 0, 400, 160),
    room("kit", "Кухня", 0, 200, 200, 400), room("liv", "Гостиная", 200, 200, 500, 400),
  ];
  const std = (kind: string, p: Pt, L = 400) => P.trOpeningStd(kind, L, P.TRED, P.trOpeningCtx(rooms, p, 45, WET));
  it("дверь у санузла — 70 (стена санузла с прихожей и его наружная стена)", () => {
    expect(std("door", [170, 80])).toBe(70);
    expect(std("door", [0, 80])).toBe(70);
  });
  it("дверь на стене с одной комнатой — входная, 90", () => {
    expect(std("door", [400, 80])).toBe(90);
  });
  it("дверь между двумя обычными комнатами — 80", () => {
    expect(std("door", [200, 300])).toBe(80);
  });
  it("окно 120 и проём 80 — не зависят от места; не шире стены", () => {
    expect([std("window", [200, 300]), std("window", [0, 80]), std("opening", [170, 80]), std("opening", [400, 80])]).toEqual([120, 120, 80, 80]);
    expect(std("door", [170, 80], 60)).toBe(60);
    expect(std("opening", [200, 300], 55)).toBe(55);
  });
  it("без места (ctx нет) — прежнее поведение: дверь 80", () => {
    expect(P.trOpeningStd("door", 400, P.TRED)).toBe(80);
    expect(P.trOpeningCtx([], [0, 0], 45, WET)).toEqual({ wet: false, exterior: true });
  });
  it("английское имя тоже санузел (то же слово, что `vnutr_imena.mokrye`)", () => {
    const r = [room("b", "Bathroom", 0, 0, 100, 100), room("h", "Hall", 100, 0, 300, 100)];
    expect(P.trOpeningCtx(r, [100, 50], 45, WET)).toEqual({ wet: true, exterior: false });
  });
});

describe("К8 · прилипание конца стены ≤ 50 см (`trEndSnap`)", () => {
  // конец куска тянут вдоль него: перпендикулярная стена `wall` (вертикальная, x = 200) едет на d; линия куска — y = 100 (`at`)
  const rooms = [room("a", "Спальня", 0, 0, 400, 200), room("b", "Склад", 600, 300, 800, 500), room("t", "Щель", 0, 300, 500, 320)];
  const wall = { axis: "x", pos: 200 };
  it("40 см до перпендикулярной стены → дотянуто ровно до неё", () => {
    const r = P.trEndSnap(rooms, wall, 100, 160, P.TRED, 12);                 // хотели x = 360, стена — x = 400: осталось 40
    expect(r).toEqual({ snap: true, d: 200, dist: 40, pos: 400 });
  });
  it("ровно 50 — липнет, 55 — нет, остаётся где отпустили", () => {
    expect(P.trEndSnap(rooms, wall, 100, 150, P.TRED, 12).snap).toBe(true);
    expect(P.trEndSnap(rooms, wall, 100, 145, P.TRED, 12)).toEqual({ snap: false, d: 145 });
  });
  it("70 см → не липнет", () => {
    expect(P.trEndSnap(rooms, wall, 100, 130, P.TRED, 12)).toEqual({ snap: false, d: 130 });
  });
  it("в обе стороны: конец ушёл влево к стене x = 0", () => {
    expect(P.trEndSnap(rooms, wall, 100, -165, P.TRED, 12)).toEqual({ snap: true, d: -200, dist: 35, pos: 0 });
  });
  it("не к параллельной куску: стены другой оси (горизонтальные) не считаются", () => {
    // у «Щели» 300…320 по y — горизонтальные рёбра; тянем вертикальную стену, их ось другая → ближайшая вертикальная стена линию y = 100 не покрывает
    expect(P.trEndSnap([room("t", "Щель", 0, 300, 500, 320)], wall, 100, 280, P.TRED, 12)).toEqual({ snap: false, d: 280 });
  });
  it("стена, что не перекрывает линию куска, не липнет (конец упёрся бы в пустоту)", () => {
    expect(P.trEndSnap(rooms, wall, 100, 395, P.TRED, 12).snap).toBe(false);   // x = 595 рядом с x = 600, но та стена идёт по y 300…500
    expect(P.trEndSnap(rooms, wall, 400, 395, P.TRED, 12)).toMatchObject({ snap: true, pos: 600 });   // линия куска y = 400 — теперь перекрыта
  });
  it("свою прежнюю линию не считаем: сдвиг на 40 от стены, у которой стоим, не откатывается назад", () => {
    expect(P.trEndSnap(rooms, { axis: "x", pos: 400 }, 100, 40, P.TRED, 12)).toEqual({ snap: false, d: 40 });
  });
  it("из двух стен берёт ближайшую; число — из plan-editor.json", () => {
    const two = [room("a", "A", 0, 0, 400, 200), room("b", "B", 430, 0, 700, 200)];
    expect(P.trEndSnap(two, wall, 100, 220, P.TRED, 12)).toMatchObject({ snap: true, pos: 430, dist: 10 });   // x = 420: до 400 — 20, до 430 — 10
    expect(P.trEndSnap(two, wall, 100, 160, P.TRED, 12).pos).toBe(400);                                      // x = 360: до 400 — 40, до 430 — 70
    const wide = load({ __TOUR_EDITOR: { ...editorLimits(), snap_wall_cm: 20 } });
    expect(wide.trEndSnap(rooms, wall, 100, 160, wide.TRED, 12).snap).toBe(false);    // 40 > 20
  });
  it("мусор на входе — без падения и без прилипания", () => {
    expect(P.trEndSnap([], wall, 100, 160, P.TRED, 12)).toEqual({ snap: false, d: 160 });
    expect(P.trEndSnap(rooms, wall, NaN, 160, P.TRED, 12)).toEqual({ snap: false, d: 160 });
    expect(P.trEndSnap(rooms, wall, 100, 160, { ...P.TRED, snap_wall_cm: 0 }, 12)).toEqual({ snap: false, d: 160 });
  });
  it("сдвиг после прилипания — ровно до стены, а не кратный шагу 5 см (стена на x = 462 → d = 262)", () => {
    const L1 = [room("l", "Левая", 0, 0, 200, 200), room("r", "Правая", 200, 0, 462, 200)];
    const w = P.trWallFrom(L1, { a: [200, 0], u: [0, 1], L: 200 }, 12);
    expect(w).toMatchObject({ axis: "x", pos: 200 });
    const s = P.trEndSnap(L1, w, 100, 260, P.TRED, 12);                          // хотели x = 460 (шаг 5 см), стена — 462
    expect(s).toMatchObject({ snap: true, pos: 462, d: 262 });
  });
});

describe("К8 · страница: проём встаёт сразу, стены не подсвечены, ручки ↔, прилипание подключено", () => {
  it("щелчок по стене в режиме вставки ставит проём шириной по месту (`troOpCtx`), не открывая выбор типа; подсветки и `troHover` нет", () => {
    const kind = cut("function troKind(kind){", "// Р4. ТЯГА СТЕНЫ");
    expect(kind.match(/trOpeningStd\(kind,e\.L,TRED,troOpCtx\(TRO\.pick\)\)/g)?.length).toBe(2);
    expect(html).toContain("function troOpCtx(pk)");
    expect(html).toContain("trOpeningCtx(pn.rooms||[],troAt(pk.edge,pk.edge.s),TR_WALL_NEAR,TR_VNUTR.mokrye)");
    expect(cut("function troAddDown(", "document.addEventListener('keydown'")).toContain("troGrab(s,e,TRO.ops[id],'m',true)");
    expect(html).not.toContain("troHover");
    expect(html).not.toContain("data-tr-add-hover");
  });
  it("у выбранного проёма на концах — круглые ручки со стрелкой ↔ вдоль проёма (у вертикальной стены — ↕); «Удалить» и размер рядом", () => {
    const ovl = cut("function troOverlay(svg){", "// всплывашка у проёма / точки");
    expect(ovl).toContain("'data-tr-op-arrow'");
    expect(ovl).toContain("'data-tr-op-h':i?'b':'a'");
    expect(ovl).toContain("'data-tr-op-h':'m'");
    expect(cut("function troPopup(", "function troPaint(")).toContain('data-tr-op="del"');
    expect(ovl).toContain("data-tr-op-lbl");
  });
  it("тяга конца куска липнет (`snapAt` → `trEndSnap`), середина куска и «Сдвинуть» — нет; зелёное кольцо и строка RU/EN", () => {
    expect(cut("function troPieceEnd(", "// «Удалить» кусок стены")).toContain("snapAt:pc.pos");
    expect(cut("function troWallStart()", "// середина стены")).not.toContain("snapAt");
    const grab = cut("function troWallGrab(svg,e){", "function troWallCommit(");
    expect(grab).toContain("W.snapAt!=null");
    expect(grab).toContain("trEndSnap(base.rooms||[],W.wall,W.snapAt,d,TRED,12)");
    expect(html).toContain("'data-tr-snap':'1'");
    expect(html).toContain("The end is pulled to the wall");
    expect(html).toContain("Конец притянут к стене");
  });
  it("функции живут в блоке TRED PURE (контроль «минус»: `REDAKTOR_PAGE=<старый index.html>` — этот файл красный)", () => {
    expect(typeof P.trEndSnap).toBe("function");
    expect(typeof P.trOpeningCtx).toBe("function");
  });
});
