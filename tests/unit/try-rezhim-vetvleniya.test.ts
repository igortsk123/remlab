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
  "вид «check» по адресу: trpBack": [/trpBack/g, 2],
  "вид «ok»: trpOk": [/trpOk/g, 4],   // Z124: +1 — `trAwaitCheck` (подтверждённого агента тур не возвращает на проверку); решают данные (`confirmedAt`/метка), набор кнопок не меняется
  "метка в браузере: tr-pd-ok": [/tr-pd-ok/g, 1],
  "покупатель: trBuyer": [/trBuyer/g, 2],
  "встроено: __EMBED": [/__EMBED/g, 31],
  "подтверждено на сервере: confirmedAt": [/confirmedAt/g, 6],
  "как на этажах: trKakEtazhi": [/trKakEtazhi/g, 22],
  "тур одним экраном: vidOdin": [/vidOdin/g, 35],
  "платная рамка: z44TabyOn": [/z44TabyOn/g, 12],
  "вкладки правки: z44TabsOn": [/z44TabsOn/g, 8],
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
  it("Z105-Б: надписи ДО подтверждения одни и те же — «Планировка верна? ✎ Исправить · ✓ Всё верно, подтвердить» — при любом режиме (рамка Z44 даёт лишь `zp.*` рядом)", () => {
    const bar = html.slice(html.indexOf("function trpBar()"), html.indexOf("async function trpCopy(b)"));
    const check = bar.slice(bar.indexOf("wrap('check'"));
    expect(check).toContain("Планировка верна?"); expect(check).toContain("Всё верно"); expect(check).toContain("', подтвердить'"); expect(check).toContain("✎ ${T('Исправить','Edit')}");
    expect(check, "подпись кнопок не зависит от рамки Z44").not.toMatch(/z44Txt\('(open|ok)'/);
    expect(check, "ветки по z44TabyOn в подписях нет — одна разметка на оба режима").not.toContain("z44TabyOn()");
  });
  it("Z105-Б: вкладки «Вручную / Автоматом» в правке — на любой странице правки, не только до подтверждения (z44TabsOn без confirmedAt)", () => {
    const def = html.split("\n").find((l) => l.startsWith("const z44TabsOn="))!;
    expect(def).toBeTruthy(); expect(def).not.toContain("confirmedAt");
    for (const fn of ["const z44Tab=", "function z44SetTab(", "const b=e.target&&e.target.closest&&e.target.closest('[data-z44-tab]')"]) {
      const at = html.indexOf(fn); expect(at, fn).toBeGreaterThan(0);
      const line = html.slice(at, html.indexOf("\n", at + (fn.startsWith("function") ? 60 : 0)) + 120);
      expect(line, fn).toContain("z44TabsOn()"); expect(line, fn).not.toContain("z44TabyOn()");
    }
    const kak = html.slice(html.indexOf("function troBarKak("), html.indexOf("function troBarHtml("));
    expect(kak).toContain("const top=z44TabsOn()?z44TopHtml('m',EN)"); expect(kak).not.toContain("z44TabyOn()");
  });
  it("Z105-Б: полоса «ok» зависит от подтверждения, не от адреса: в trpBar нет trpBack", () => {
    const bar = html.slice(html.indexOf("function trpBar()"), html.indexOf("async function trpCopy(b)"));
    expect(bar).not.toContain("trpBack"); expect(bar).toContain("if(trpOk())return wrap('ok'");
    const ok = bar.slice(bar.indexOf("wrap('ok'"), bar.indexOf("const two=document.getElementById('pgTwo')"));
    for (const need of ["✓ ${T('Планировка подтверждена'", "data-trp-url", 'data-tr-op="open"', "data-trp=\"copy\"", "data-trp=\"v3d\""]) expect(ok, need).toContain(need);
  });
  it("«✎ Исправить» есть в обоих видах полосы плана — «check» и «ok» (одна и та же кнопка `data-tr-op=\"open\"`)", () => {
    const bar = html.slice(html.indexOf("function trpBar()"), html.indexOf("async function trpCopy(b)"));
    const ok = bar.slice(bar.indexOf("wrap('ok'"), bar.indexOf("const two=document.getElementById('pgTwo')"));
    const check = bar.slice(bar.indexOf("wrap('check'"));
    expect(ok).toContain('data-tr-op="open"');
    expect(check).toContain('data-tr-op="open"');
  });
});
