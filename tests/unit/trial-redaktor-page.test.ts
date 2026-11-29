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
const NAMES = ["TRE_TXT", "TRED_DEF", "TRED", "tredLim", "tredErr", "trErrKey"];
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
