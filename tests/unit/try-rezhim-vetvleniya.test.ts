import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Сторож «один шаблон» (Z105, владелец TG 4013–4015: «любое изменение /try затрагивало и сотню и наоборот, это одна и та же страница»).
// Страница `tools/scout/flat215-demo/index.html` — ОДНА для /try и сотни: режим (адрес, метка в браузере, выключатели, встроенный показ) может менять только ДАННЫЕ,
// но не набор кнопок и панелей. Здесь — белый список мест, где страница смотрит на режим: сколько раз встречается каждая проверка в строках кода (полностью закомментированные
// строки `//` не считаются). Появилась новая проверка режима или исчезла старая — тест падает: не «чинить число», а решить, меняет ли новая ветка вид (тогда — нет;
// вид решают данные и право `k`), и параллельно держать зелёным `e2e/trial-plan-paritet.spec.ts` (кнопки /try и сотни совпадают). Число обновлять только вместе с этим решением.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const code = html.split("\n").filter((l) => !/^\s*\/\//.test(l)).join("\n");
const count = (re: RegExp): number => (code.match(re) ?? []).length;

// проверка → сколько раз в коде страницы (на 21.12.2026, origin/main + Z105)
const MODE_CHECKS: Record<string, [RegExp, number]> = {
  "адрес: staryj": [/staryj/g, 7],
  "вид «check» по адресу: trpBack": [/trpBack/g, 3],
  "вид «ok»: trpOk": [/trpOk/g, 2],
  "метка в браузере: tr-pd-ok": [/tr-pd-ok/g, 1],
  "метка в адресе: pd=1": [/pd=1/g, 1],
  "покупатель: trBuyer": [/trBuyer/g, 2],
  "встроено: __EMBED": [/__EMBED/g, 31],
  "подтверждено на сервере: confirmedAt": [/confirmedAt/g, 6],
  "как на этажах: trKakEtazhi": [/trKakEtazhi/g, 22],
  "тур одним экраном: vidOdin": [/vidOdin/g, 35],
  "платная рамка: z44TabyOn": [/z44TabyOn/g, 18],
  "выключатель dorabotka_try": [/dorabotka_try/g, 4],
  "выключатель try_kak_etazhi": [/try_kak_etazhi/g, 1],
  "флаги экрана: __TOUR_EKRAN": [/__TOUR_EKRAN/g, 16],
};

describe("страница плана: ветвления по режиму — белый список (Z105)", () => {
  it("страница читается", () => { expect(code.length).toBeGreaterThan(1_000_000); });
  it("число проверок режима не изменилось (иначе — решить: вид меняют только данные; обновить число вместе с e2e-паритетом)", () => {
    const now = Object.fromEntries(Object.entries(MODE_CHECKS).map(([k, [re]]) => [k, count(re)]));
    const was = Object.fromEntries(Object.entries(MODE_CHECKS).map(([k, [, n]]) => [k, n]));
    expect(now, "фактические числа: " + JSON.stringify(now)).toEqual(was);
  });
  it("«✎ Исправить» есть в обоих видах полосы плана — «check» и «ok» (одна и та же кнопка `data-tr-op=\"open\"`)", () => {
    const bar = html.slice(html.indexOf("function trpBar()"), html.indexOf("async function trpCopy(b)"));
    const ok = bar.slice(bar.indexOf("wrap('ok'"), bar.indexOf("const two=document.getElementById('pgTwo')"));
    const check = bar.slice(bar.indexOf("wrap('check'"));
    expect(ok).toContain('data-tr-op="open"');
    expect(check).toContain('data-tr-op="open"');
  });
});
