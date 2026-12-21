import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { dorabotkaEkran } from "@/lib/trial/tour-page";
import { dorabotkaTryOn } from "@/lib/trial/dorabotka-switch";

// Z44 К6: кнопка «Редактировать» + «Подтвердить планировку» и табы «Вручную | Автоматом» (макет «❓58 да»).
// Тест гоняет настоящий блок `Z44 TABY` страницы на заглушках и сверяет места подключения в `trpBar` / `troBarKak` / `troBarHtml`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string): string => { const i = html.indexOf(from), j = html.indexOf(to, i + 1); return i >= 0 && j > i ? html.slice(i, j) : ""; };
const block = cut("/* Z44 TABY START */", "/* Z44 TABY END */");

type Api = {
  z44TabyOn: () => boolean; z44Tab: () => string; z44Txt: (k: string, en?: boolean) => string; z44TopHtml: (t: string, en: boolean) => string;
  z44AutoBar: (en: boolean) => string; z44SetTab: (t: string) => void; z44TabyInit: () => void;
  TRO: Record<string, unknown>; calls: { plan: number }; listeners: Array<(e: unknown) => void>;
};
type O = { on?: boolean; trial?: boolean; editable?: boolean; confirmedAt?: string | null; embed?: boolean; troOn?: boolean };
function env(o: O = {}) {
  const win: Record<string, unknown> = { __TOUR_EKRAN: o.on === false ? {} : { dorabotka_try: true }, __EMBED: o.embed };
  const TRO = { on: o.troOn ?? false, sel: "x", add: "window", wall: {}, pick: {}, drag: {}, hover: {}, ask: true, err: "boom", busy: false };
  const TCF = { ed: { confirmedAt: o.confirmedAt ?? null } };
  const calls = { plan: 0 };
  const listeners: Array<(e: unknown) => void> = [];
  const doc = { addEventListener: (_t: string, f: (e: unknown) => void) => { listeners.push(f); } };
  const api = new Function("window", "document", "TRIAL", "trEditable", "TRO", "TCF", "flatPlan",
    `${block}\nreturn {Z44T, z44TabyOn, z44Tab, z44Txt, z44TopHtml, z44AutoBar, z44SetTab, z44TabyInit};`)(
    win, doc, () => o.trial !== false, () => o.editable !== false, TRO, TCF, () => { calls.plan++; });
  return { ...api, TRO, calls, listeners } as Api;
}

describe("К6 · блок Z44 TABY на странице", () => {
  it("блок найден и не пустой", () => { expect(block.length).toBeGreaterThan(800); });
  it("надписи — по макету, RU/EN парами, слова «нейросеть» нет", () => {
    const e = env();
    expect(e.z44Txt("m")).toBe("Вручную");
    expect(e.z44Txt("a")).toBe("Автоматом");
    expect(e.z44Txt("open")).toBe("Редактировать");
    expect(e.z44Txt("ok")).toBe("Подтвердить планировку");
    expect(e.z44Txt("em")).toBe("Нажмите на стену, окно или дверь, чтобы поправить.");
    expect(e.z44Txt("ea")).toBe("Обведите рамкой, что не так, — система исправит только это.");
    for (const k of ["m", "a", "tabs", "em", "ea", "open", "ok"]) {
      expect(e.z44Txt(k, true)).toMatch(/^[\x20-\x7e—]+$/);
      expect(e.z44Txt(k)).not.toMatch(/нейросет/i);
    }
  });
});

describe("К6 · кто видит кнопку и табы", () => {
  it("выключатель включён + агент с ключом + до «Подтвердить» → да", () => { expect(env().z44TabyOn()).toBe(true); });
  it("выключатель ВЫКЛ → нет (страница прежняя)", () => { expect(env({ on: false }).z44TabyOn()).toBe(false); });
  it("покупатель (нет ключа / не правка) → нет", () => { expect(env({ editable: false }).z44TabyOn()).toBe(false); });
  it("не проба → нет", () => { expect(env({ trial: false }).z44TabyOn()).toBe(false); });
  it("после «Подтвердить» → нет", () => { expect(env({ confirmedAt: "2026-12-17T10:00:00Z" }).z44TabyOn()).toBe(false); });
  it("во встроенном виде → нет", () => { expect(env({ embed: true }).z44TabyOn()).toBe(false); });
  it("значение флага не `true` (строка «1») → нет", () => {
    const f = new Function("window", "document", "TRIAL", "trEditable", "TRO", "TCF", "flatPlan", `${block}\nreturn z44TabyOn;`);
    expect(f({ __TOUR_EKRAN: { dorabotka_try: "1" } }, { addEventListener() {} }, () => true, () => true, {}, { ed: null }, () => {})()).toBe(false);
  });
});

describe("К6 · табы", () => {
  it("верх полосы: два таба, выбранный отмечен, под ним одна строка пояснения", () => {
    const e = env();
    const m = e.z44TopHtml("m", false), a = e.z44TopHtml("a", false);
    expect(m).toContain('role="tablist"');
    expect(m).toMatch(/data-z44-tab="m"[^>]*aria-selected="true"/);
    expect(m).toMatch(/data-z44-tab="a"[^>]*aria-selected="false"/);
    expect(m.match(/class="st z44-exp"/g)?.length).toBe(1);
    expect(m).toContain("Нажмите на стену, окно или дверь, чтобы поправить.");
    expect(a).toMatch(/data-z44-tab="a"[^>]*aria-selected="true"/);
    expect(a).toContain("Обведите рамкой, что не так, — система исправит только это.");
    expect(a).not.toContain("Нажмите на стену");
  });
  it("английская версия без кириллицы", () => { const e = env(); expect(e.z44TopHtml("a", true) + e.z44AutoBar(true)).not.toMatch(/[А-Яа-яЁё]/); });
  it("полоса «Автоматом» — только табы и место под рамки (кнопок ручной правки нет)", () => {
    const h = env().z44AutoBar(false);
    expect(h).toContain('data-z44-host="ramki"');
    expect(h).not.toMatch(/data-tr-add|data-tr-op=/);
  });
  it("переключение на «Автоматом»: выбор и режимы снимаются, план перерисован; повтор того же таба ничего не делает", () => {
    const e = env({ troOn: true });
    e.z44SetTab("a");
    expect(e.z44Tab()).toBe("a");
    expect(e.TRO).toMatchObject({ sel: null, add: "", wall: null, pick: null, drag: null, hover: null, ask: false, err: "" });
    expect(e.calls.plan).toBe(1);
    e.z44SetTab("a");
    expect(e.calls.plan).toBe(1);
    e.z44SetTab("m");
    expect(e.z44Tab()).toBe("m");
  });
  it("вне режима правки таб всегда «Вручную»; неизвестный таб и занятость игнорируются", () => {
    const e = env({ troOn: false });
    e.z44SetTab("a");
    expect(e.z44Tab()).toBe("m");
    const b = env({ troOn: true }); b.TRO.busy = true; b.z44SetTab("a"); expect(b.calls.plan).toBe(0);
    const c = env({ troOn: true }); c.z44SetTab("zzz"); expect(c.calls.plan).toBe(0);
  });
  it("при выключенном выключателе таб не переключается", () => { const e = env({ on: false, troOn: true }); e.z44SetTab("a"); expect(e.calls.plan).toBe(0); expect(e.z44Tab()).toBe("m"); });
  it("щелчок по табу перехватывается один раз; init повторно не вешает обработчик", () => {
    const e = env({ troOn: true });
    e.z44TabyInit(); e.z44TabyInit();
    expect(e.listeners.length).toBe(1);
    let stopped = 0;
    e.listeners[0]!({ target: { closest: () => ({ getAttribute: () => "a" }) }, preventDefault() {}, stopPropagation() { stopped++; } });
    expect(e.z44Tab()).toBe("a"); expect(stopped).toBe(1);
  });
});

describe("К6 · места подключения в полосах", () => {
  it("Z105-Б: надписи trpBar одни при любом выключателе — «Исправить / Всё верно, подтвердить»; рамка Z44 даёт только счётчик и «некорректна» (zp.*) рядом", () => {
    const bar = cut("function trpBar(){", "async function trpCopy(b)");
    expect(bar).not.toContain("z44TabyOn()");
    expect(bar).not.toContain("z44Txt('open',EN)");
    expect(bar).not.toContain("z44Txt('ok',EN)");
    expect(bar).toContain("z44rBarParts(EN)");
    expect(bar).toContain("T('Исправить','Edit')");
    expect(bar).toContain("T('Всё верно','All correct')");
  });
  it("«Отредактировать планировку» в `tcfBarHtml`-кнопке заменяется только при включённом", () => {
    expect(html).toContain("${z44TabyOn()?z44Txt('open',EN):T('Отредактировать планировку','Edit the layout')}");
  });
  it("troBarKak: табы наверху ручной полосы, «Автоматом» отдаёт полосу рамкам; пояснение без второй подсказки", () => {
    const k = cut("function troBarKak(n){", "function troBarHtml(");
    expect(k).toContain("z44TopHtml('m',EN)");
    expect(k).toContain("if(z44Tab()==='a')return z44AutoBar(EN);");
    expect(k).toContain("z44TabsOn()?`<b data-tr-op-info></b>`:T('Нажмите на стену, дверь или окно'");
    expect(k).toContain("Отмена");
  });
  it("вход в правку начинается с «Вручную»", () => { expect(cut("function troBarHtml(", "function tcfBarHtml(")).toContain("Z44T.tab='m';"); });
  it("рамочный блок К7 на месте: крючки Init и Mount живые (поведение — `trial-dorabotka-ramki.test.ts`)", () => {
    const r = cut("/* Z44 RAMKI START */", "/* Z44 RAMKI END */").replace(/\s/g, "");
    expect(r).toContain("functionz44RamkiInit(){");
    expect(r).toContain("functionz44RamkiMount(host){");
  });
  it("стили табов лежат в своём блоке", () => { expect(cut("/* Z44 TABY CSS START */", "/* Z44 TABY CSS END */")).toContain(".z44-tab"); });
});

describe("К6 · выключатель на сервере", () => {
  it("по умолчанию ВЫКЛ; только строка «1» включает", () => {
    expect(dorabotkaTryOn({})).toBe(false);
    expect(dorabotkaTryOn({ TRIAL_DORABOTKA: "0" })).toBe(false);
    expect(dorabotkaTryOn({ TRIAL_DORABOTKA: "true" })).toBe(false);
    expect(dorabotkaTryOn({ TRIAL_DORABOTKA: "1" })).toBe(true);
  });
  it("в страницу уходит флаг dorabotka_try (булево)", () => {
    const prev = process.env.TRIAL_DORABOTKA;
    try {
      delete process.env.TRIAL_DORABOTKA; expect(dorabotkaEkran()).toEqual({ dorabotka_try: false });
      process.env.TRIAL_DORABOTKA = "1"; expect(dorabotkaEkran()).toEqual({ dorabotka_try: true });
    } finally { if (prev === undefined) delete process.env.TRIAL_DORABOTKA; else process.env.TRIAL_DORABOTKA = prev; }
  });
});
