import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import SLOY from "@/tools/etazhi-stranica/pokaz-sloy.json";
import { ZHDI_CSS, obolochka } from "@/lib/trial/pokaz-sloy";

// Z45 (владелец TG 6410): при переходе на «Проверку планировки» не мелькает ни прежний скелет страницы, ни недорисованная оболочка.
// Путь: адрес тура с ключом агента → оболочка (рамка внутри грузит страницу) → страница «до подтверждения» уводит в мастер `?staryj=1#plan`.
// Теперь оболочка и мастер сменяют друг друга под одной заглушкой «Загружаем планировку…», а страница внутри сперва говорит «ухожу в мастер», потом (если не уходит) шлёт данные.
const index = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const vid = readFileSync("tools/etazhi-stranica/pokaz-vid.js", "utf8");
const obol = readFileSync("tools/etazhi-stranica/pokaz-obolochka.js", "utf8");

describe("оболочка боевого тура: заглушка для человека с ключом", () => {
  const ru = obolochka(SLOY, { lang: "ru" }), en = obolochka(SLOY, { lang: "en" });
  it("стили заглушки и скрипт, ставящий класс только при ключе правки `k` из 22 знаков", () => {
    expect(ru).toContain(ZHDI_CSS);
    expect(ru).toMatch(/\[\?&\]k=\[A-Za-z0-9_-\]\{22\}\(&\|\$\)\/\.test\(location\.search\)\)document\.documentElement\.classList\.add\("zhdi"\)/);
  });
  it("заглушка стоит РАНЬШЕ стилей и тела оболочки (первая отрисовка уже под ней)", () => {
    expect(ru.indexOf("html.zhdi::before")).toBeGreaterThan(0);
    expect(ru.indexOf("html.zhdi::before")).toBeLessThan(ru.indexOf("<title>"));
    expect(ru.indexOf("<title>")).toBeLessThan(ru.indexOf('id="app"'));
  });
  it("язык: EN — `data-zl=\"en\"` и английская надпись; RU — без атрибута", () => {
    expect(en).toContain('<html lang="ru" data-zl="en">'); expect(ru).toContain('<html lang="ru">');
    expect(ZHDI_CSS).toContain("Пожалуйста, подождите…"); expect(ZHDI_CSS).toContain('html.zhdi[data-zl="en"]::before,html.pg-wait.pg-en::before{content:"Please wait…"');
    expect(ZHDI_CSS).not.toContain("Загружаем");
    // e2e/trial.spec.ts:488 (CI 17.12): заглушка не должна перехватывать нажатия — иначе кнопки оболочки (язык «EN») недоступны, пока страница не прислала данные
    expect((ZHDI_CSS.match(/pointer-events:none/g) ?? []).length).toBe(2);
  });
  it("показ (не боевой) заглушки не получает", () => {
    const pokaz = obolochka(SLOY);
    expect(pokaz).not.toContain("html.zhdi"); expect(pokaz).not.toContain("classList.add(\"zhdi\")");
  });
  it("оболочка снимает заглушку на первых данных, при переходе — нет, и по таймеру 15 с", () => {
    expect(obol).toContain("function zhdiOff()");
    expect(obol).toMatch(/type === 'dannye'\) \{ prishli\(e\.data\.d\); return zhdiOff\(\); \}/);
    expect(obol).toMatch(/setTimeout\(zhdiOff, 15000\)/);
    expect(obol).not.toMatch(/staryj\([^)]*\)[^\n]*zhdiOff/);
  });
});

describe("страница тура внутри оболочки: сперва «ухожу в мастер», потом данные", () => {
  const poslat = vid.slice(vid.indexOf("function poslat()"), vid.indexOf("var podborOtkryt"));
  it("проверка `trAwaitConfirm` стоит ДО отправки `dannye` и обрывает функцию", () => {
    const iUhod = poslat.indexOf("type: 'staryj'"), iDannye = poslat.indexOf("type: 'dannye'");
    expect(iUhod).toBeGreaterThan(0); expect(iDannye).toBeGreaterThan(iUhod);
    expect(poslat.slice(iUhod, iDannye)).toContain("return;");
  });
  it("после ухода данные оболочке больше не шлются (её заглушка держится до перехода)", () => {
    expect(poslat).toMatch(/if \(!sdannymi \|\| ushli\) return;/);
  });
});

describe("мастер ?staryj=1&k=…#plan: заглушка вместо прежнего скелета", () => {
  const head = index.slice(0, index.indexOf("</head>"));
  const i0 = index.indexOf("МАСТЕР «ВАША ПЛАНИРОВКА» БЕЗ МЕЛЬКАНИЯ"), snip = index.slice(i0, index.indexOf("})();</script>", i0));
  it("стили — те же, что у оболочки (`ZHDI_CSS`), и в самом начале головы", () => {
    expect(index.indexOf(ZHDI_CSS.slice(0, 200))).toBeGreaterThan(0);
    expect(index).toContain(ZHDI_CSS);
    expect(head.indexOf(ZHDI_CSS)).toBeLessThan(head.indexOf("<script>"));
  });
  it("условие — только `staryj=1` + ключ из 22 знаков + `#plan`; без любого из них страница как была", () => {
    expect(snip).toContain("/[?&]staryj=1(&|$)/.test(q)");
    expect(snip).toContain("/[?&]k=[A-Za-z0-9_-]{22}(&|$)/.test(q)");
    expect(snip).toContain("location.hash!=='#plan'");
  });
  it("снимается: есть полоса проверки / данные пришли и прошло 1,5 с / 12 с — зависшей заглушки не бывает", () => {
    expect(snip).toContain(".tr-ob.tr-pd"); expect(snip).toContain(">1500"); expect(snip).toContain(">12000");
    expect(snip).toContain("h.classList.remove('zhdi')");
  });
  it("настоящая заглушка работает: на адресе мастера класс ставится и снимается (скрипт на заглушках)", () => {
    const run = (search: string, hash: string, ready: boolean) => {
      const cls = new Set<string>(); const attrs: Record<string, string> = {};
      const h = { classList: { add: (c: string) => cls.add(c), remove: (c: string) => cls.delete(c) }, setAttribute: (k: string, v: string) => { attrs[k] = v; } };
      const timers: Array<() => void> = []; let now = 1000; const D = ready ? {} : null;
      const f = new Function("location", "document", "setTimeout", "Date", "D", snip.slice(snip.indexOf("(function(){")) + "})();");
      f({ search, hash }, { documentElement: h, querySelector: () => (ready ? {} : null) }, (fn: () => void) => { timers.push(fn); return 0; }, { now: () => now }, D);
      return { cls, attrs, step: () => { now += 20000; timers.shift()?.(); } };
    };
    const K = "A".repeat(22);
    const a = run(`?lang=en&k=${K}&staryj=1`, "#plan", false);
    expect(a.cls.has("zhdi")).toBe(true); expect(a.attrs["data-zl"]).toBe("en");
    a.step(); expect(a.cls.has("zhdi")).toBe(false);                      // молчит >12 с — снята
    const b = run(`?lang=ru&k=${K}&staryj=1`, "#plan", true);
    expect(b.cls.has("zhdi")).toBe(false);                                // полоса проверки уже есть — снята сразу
    expect(run(`?lang=ru&staryj=1`, "#plan", false).cls.has("zhdi")).toBe(false);       // без ключа — покупательский прежний тур, как был
    expect(run(`?lang=ru&k=${K}`, "#plan", false).cls.has("zhdi")).toBe(false);         // не мастер
    expect(run(`?lang=ru&k=${K}&staryj=1&otkat=1`, "", false).cls.has("zhdi")).toBe(false);   // самооткат без #plan — как был
  });
});

// Одна заглушка загрузки везде (владелец TG 6755–6757): «Пожалуйста, подождите…» с ползунком — вместо серого скелета тура, пустой оболочки и надписей «Загружаем …».
describe("единая заглушка «Пожалуйста, подождите…» с ползунком", () => {
  const host = readFileSync("tools/etazhi-stranica/sotnya-try/index.html", "utf8");
  const i0 = index.indexOf("ЗАГРУЗКА ТУРА — ОДНА ЗАГЛУШКА"), snip = index.slice(i0, index.indexOf("})();</script>", i0));
  it("ползунок, а не кружок; тот же текст у оболочки, страницы тура, листов `?p=` и внешней страницы сотни", () => {
    expect(ZHDI_CSS).toContain("animation:zhdiK 1.1s ease-in-out infinite alternate");
    expect(ZHDI_CSS).toContain("@keyframes zhdiK{to{background-position:100% 0}}");
    expect(ZHDI_CSS).not.toContain("border-radius:50%");
    expect(index).toContain("html.pg-wait::before");
    expect(index).not.toContain("Загружаем лист…");
    expect(host).toContain("Пожалуйста, подождите…"); expect(host).toContain("animation: zhdiK 1.1s ease-in-out infinite alternate");
    expect(JSON.parse(readFileSync("tools/etazhi-stranica/pokaz-i18n.json", "utf8")).ru.zhdem).toBe("Пожалуйста, подождите…");
    expect(JSON.parse(readFileSync("tools/etazhi-stranica/pokaz-i18n.json", "utf8")).en.zhdem).toBe("Please wait…");
    expect(JSON.stringify(SLOY.i18n)).toContain("Пожалуйста, подождите…");
  });
  it("страница тура верхнего уровня: заглушка ставится на любом адресе, снимается когда скелет заменён / через 1,5 с после данных / 12 с; рамка и мастер — не трогает", () => {
    const run = (search: string, hash: string, top: boolean, skel: boolean, D: unknown) => {
      const cls = new Set<string>(); const attrs: Record<string, string> = {}; const timers: Array<() => void> = []; let now = 1000;
      const h = { classList: { add: (c: string) => cls.add(c), remove: (c: string) => cls.delete(c) }, setAttribute: (k: string, v: string) => { attrs[k] = v; } };
      const win: Record<string, unknown> = {}; win.top = top ? win : {};
      const doc = { documentElement: h, querySelector: () => (skel ? {} : null) };
      const f = new Function("location", "document", "setTimeout", "Date", "window", "D", snip.slice(snip.indexOf("(function(){")) + "})();");
      f({ search, hash }, doc, (fn: () => void) => { timers.push(fn); return 0; }, { now: () => now }, win, D);
      return { cls, attrs, step: (ms: number) => { now += ms; timers.shift()?.(); } };
    };
    const K = "A".repeat(22);
    const a = run("?lang=en", "", true, true, null);
    expect(a.cls.has("zhdi")).toBe(true); expect(a.attrs["data-zl"]).toBe("en");
    a.step(100); expect(a.cls.has("zhdi")).toBe(true);                 // данных нет — держится
    a.step(20000); expect(a.cls.has("zhdi")).toBe(false);              // молчит >12 с — снята
    const b = run("?lang=ru", "", true, false, {}); b.step(0);           // данные есть, скелета нет — снята сразу
    expect(b.cls.has("zhdi")).toBe(false);
    const c = run("?lang=ru", "", true, true, {}); c.step(100); expect(c.cls.has("zhdi")).toBe(true);   // данные есть, скелет ещё стоит — держится
    c.step(2000); expect(c.cls.has("zhdi")).toBe(false);               // скелет не ушёл, но прошло 1,5 с — снята
    expect(run("?lang=ru", "", false, true, null).cls.has("zhdi")).toBe(false);          // рамка (3D-окно, встройка, оболочка) — не трогаем
    expect(run(`?lang=ru&k=${K}&staryj=1`, "#plan", true, true, null).cls.has("zhdi")).toBe(false);   // мастер — своя заглушка выше
  });
  it("«Исходный лист»: пока картинка не загрузилась — заглушка в окне листа, а не пустая картинка с подписью", () => {
    expect(index).toContain(".pg-img:not(.pg-ok){display:none}");
    expect(index).toContain(".pg-img.pg-ok+.pg-ld{display:none}");
    expect(index).toContain("im.addEventListener('load',function(){ im.classList.add('pg-ok'); });");
    expect(index).toContain("T('Пожалуйста, подождите…','Please wait…')");
    expect(index).toContain("ws.appendChild(im); ws.appendChild(ld);");
    expect(index).toContain("im.classList.remove('pg-ok'); im.src=url;");
  });
  it("«Исходный лист» на телефоне: лист синхронного декодирования — первый кадр после клика по вкладке не пустой (плашка снята, лист ещё не нарисован)", () => {
    expect(index).toMatch(/im\.id='pgImg';[^\n]*im\.decoding='sync';/);
    expect(index).not.toMatch(/im\.id='pgImg'[^\n]*im\.decoding='async'/);
  });
  it("внешняя страница сотни: заглушка поверх рамки при каждой смене листа, до полосы проверки; не дольше 12 с и не перехватывает нажатия", () => {
    expect(host).toContain("zhdiPokazat(o);");
    expect(host).toContain('d.querySelector(".tr-ob.tr-pd")'); expect(host).toContain("Date.now() - t0 > 12000");
    expect(host).toMatch(/#zhdi \{[^}]*pointer-events: none/);
  });
});
