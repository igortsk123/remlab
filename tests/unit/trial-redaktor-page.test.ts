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
const NAMES = ["TRE_TXT", "TRED_DEF", "TRED", "tredLim", "tredErr", "trErrKey", "tredR2", "trAreaWL", "trAreaToDims"];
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
    expect(html).toContain("value=\"${trFmt(trAreaWL(W1,L1),2)}\"");
    expect(html).toContain("Ai.value=trFmt(trAreaWL(w,l),2)");
    expect(html).toContain("a:d.w>0&&d.d>0?trAreaWL(d.w/100,d.d/100):a0");
  });
});

describe("пределы из plan-editor.json — один источник", () => {
  it("запасные значения страницы = файл правил", () => {
    for (const k of ["door_min_cm", "door_max_cm", "door_default_cm", "window_default_cm", "opening_default_cm"] as const) expect(L.TRED_DEF?.[k], k).toBe(PLAN_EDITOR[k]);
  });
  it("injectTour кладёт window.__TOUR_EDITOR из файла (только числа), tredLim берёт их поверх запасных", () => {
    const out = injectTour("<html><head></head><body></body></html>", "a".repeat(22), 1);
    const m = /window\.__TOUR_EDITOR=(\{.*\});/.exec(out);
    expect(m).not.toBeNull();
    expect(JSON.parse(m![1]!)).toEqual(editorLimits());
    expect(editorLimits().door_max_cm).toBe(PLAN_EDITOR.door_max_cm);
    expect(Object.keys(editorLimits()).some((k) => k.startsWith("_"))).toBe(false);
    expect(L.tredLim?.({ __TOUR_EDITOR: { door_max_cm: 170, _why: "x" } }).door_max_cm).toBe(170);
    expect(L.tredLim?.({}).door_max_cm).toBe(PLAN_EDITOR.door_max_cm);
  });
});
