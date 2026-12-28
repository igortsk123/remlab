import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";
import FON_TRY from "@/tools/floorplan/etazhi/rules/fon-try.json";
import { fonEkran, injectTour } from "@/lib/trial/tour-page";

// Z30 Ф5 «модели заранее» (план советника fon-try-07; выключатель `prefetch_srazu`, по умолчанию выкл): страница агента качает модели комнат на устройство, как только
// в туре есть мебель, а не когда он откроет «3D»; ждёт мебель по ответу нейросети (`mebel_srazu`) опросом версии; тихая строка «3D готовим в фоне».
// Блок страницы — прямо из `flat215-demo/index.html`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const a = html.indexOf("const FON={t0:"), b = html.indexOf("function fonStart(){");
if (a < 0 || b < a) throw new Error("в странице нет блока «модели заранее» (FON)");
const BLOCK = html.slice(a, html.indexOf("\n", b));

type Opt = { prefetch?: boolean; mebel?: boolean; ios?: boolean; key?: boolean; embed?: boolean; await?: boolean; items?: boolean; mcOk?: boolean; en?: boolean; tro?: boolean; in3d?: boolean };

function stand(o: Opt = {}) {
  const calls: unknown[] = [];
  const el: { id: string; textContent: string; parentNode: unknown; remove: () => void; setAttribute: () => void } = {
    id: "", textContent: "", parentNode: null, setAttribute: () => {}, remove() { el.parentNode = null; },
  };
  const host = { appendChild: (x: typeof el) => { x.parentNode = host; } };
  const doc = {
    getElementById: (id: string) => (id === "pgTwo" ? host : id === "fonLine" && el.parentNode ? el : null),
    createElement: () => el, querySelector: () => null, activeElement: null as null | { tagName: string },
  };
  const env = {
    window: { __TOUR_EKRAN: { fon_prefetch: o.prefetch ?? true, fon_mebel: o.mebel ?? true }, __EMBED: !!o.embed, requestIdleCallback: undefined },
    document: doc, TRIAL: () => true, trEditable: () => o.key !== false, MC_IOS: !!o.ios, LANG: o.en ? "en" : "ru",
    allVariants: () => (o.items ? [{ items: [{ role: "bed" }] }] : [{ items: [] }]), trAwaitConfirm: () => o.await ?? !o.items,
    TRO: { on: !!o.tro }, tcfIn3D: () => !!o.in3d,
    MC: { ok: o.mcOk ?? true, running: false, t: 0 },
    mcQueue: (f?: unknown) => { calls.push(f); env.MC.running = true; return new Promise<void>((ok) => { done = () => { env.MC.running = false; ok(); }; }); },
  };
  let done = () => {};
  const names = Object.keys(env);
  const api = new Function(...names, `${BLOCK}; return {FON, fonOn, fonWait, fonHas, fonBusy, fonLineUi, mcFon, fonStart, FON_WAIT_MS};`)(...names.map((n) => (env as Record<string, unknown>)[n])) as {
    FON: { t0: number; pre: boolean }; fonOn: () => boolean; fonWait: () => boolean; fonHas: () => boolean; fonBusy: () => boolean; fonLineUi: () => void; mcFon: () => void; fonStart: () => void; FON_WAIT_MS: number;
  };
  return { ...api, calls, el, doc, env, finish: () => done() };
}

afterEach(() => { vi.useRealTimers(); });

describe("выключатель «модели заранее»", () => {
  it("в поставляемом файле «модели заранее» вкл (Z177), мебель сразу вкл, страница получает оба значения (`__TOUR_EKRAN`)", () => {
    expect(FON_TRY.prefetch_srazu).toBe(true);
    expect(fonEkran()).toEqual({ fon_mebel: true, fon_prefetch: true });   // мебель сразу включена владельцем (TG 6475 №49)
    const page = injectTour("<html><head></head><body></body></html>", "t1t1t1t1t1t1t1t1t1t1t1", 0);
    const got = JSON.parse(page.match(/window\.__TOUR_EKRAN=(\{[^;]*\});/)![1]!);
    expect(got.fon_prefetch).toBe(true);
    expect(got.fon_mebel).toBe(true);
  });
  it("выкл / iPhone / без ключа агента / во встроенной рамке — страница ничего не делает", () => {
    for (const o of [{ prefetch: false }, { ios: true }, { key: false }, { embed: true }]) {
      const s = stand({ ...o, items: true });
      expect(s.fonOn(), JSON.stringify(o)).toBe(false);
      s.fonStart(); vi.useFakeTimers(); s.mcFon(); vi.runAllTimers();
      expect(s.calls, JSON.stringify(o)).toEqual([]);
      expect(s.el.parentNode).toBeNull();
    }
  });
});

describe("очередь моделей по публикации мебели", () => {
  it("мебель в туре есть — очередь идёт сразу, без сцены (`mcQueue(true)`), строка видна, пока качается, и гаснет, когда всё скачано", async () => {
    vi.useFakeTimers();
    const s = stand({ items: true });
    s.fonStart(); expect(s.calls).toEqual([]);   // не в тот же миг: сперва страница рисуется
    vi.advanceTimersByTime(2000);
    expect(s.calls).toEqual([true]);
    expect(s.el.parentNode).not.toBeNull(); expect(s.el.textContent).toBe("Готовим 3D-тур. Вы можете продолжать проверку планировки");
    s.finish(); await Promise.resolve(); await Promise.resolve();
    expect(s.el.parentNode).toBeNull();
  });
  it("английская страница — английская строка", () => {
    const s = stand({ items: true, en: true });
    s.FON.pre = true; s.env.MC.running = true; s.fonLineUi();
    expect(s.el.textContent).toBe("We’re preparing your 3D tour. You can keep checking the layout");
  });
  it("мебели ещё нет (стены) — очередь не стартует, строка есть: ждём мебель", () => {
    vi.useFakeTimers();
    const s = stand({ items: false });
    s.fonStart(); vi.advanceTimersByTime(5000);
    expect(s.calls).toEqual([]); expect(s.fonWait()).toBe(true); expect(s.el.parentNode).not.toBeNull();
  });
  it("ждём мебель не дольше срока: мебель не пришла — строка гаснет, прежний путь остаётся", () => {
    vi.useFakeTimers();
    const s = stand({ items: false });
    s.fonStart(); expect(s.fonWait()).toBe(true);
    vi.advanceTimersByTime(s.FON_WAIT_MS + 1000);
    expect(s.fonWait()).toBe(false); s.fonLineUi(); expect(s.el.parentNode).toBeNull();
  });
  it("воркер без мебели сразу (`mebel_srazu` выкл) — страница не ждёт и строки не рисует", () => {
    const s = stand({ items: false, mebel: false });
    s.fonStart(); expect(s.fonWait()).toBe(false); expect(s.el.parentNode).toBeNull();
  });
  it("кэша нет (`MC.ok` ложь) или очередь уже идёт — второй раз не запускаем", () => {
    vi.useFakeTimers();
    const s1 = stand({ items: true, mcOk: false }); s1.mcFon(); vi.runAllTimers(); expect(s1.calls).toEqual([]);
    const s2 = stand({ items: true }); s2.env.MC.running = true; s2.mcFon(); vi.runAllTimers(); expect(s2.calls).toEqual([]);
  });
});

describe("обновление страницы, когда мебель опубликована", () => {
  it("не обновляем, пока агент правит план, печатает или открыл 3D", () => {
    expect(stand({ tro: true }).fonBusy()).toBe(true);
    expect(stand({ in3d: true }).fonBusy()).toBe(true);
    const s = stand(); s.doc.activeElement = { tagName: "INPUT" }; expect(s.fonBusy()).toBe(true);
    s.doc.activeElement = { tagName: "BODY" }; expect(s.fonBusy()).toBe(false);
  });
  it("опрос версии идёт, пока ждём мебель (`fonWait`); обновление — только когда не занят; без ожидания — как было", () => {
    expect(html).toContain("if(!allVariants().some(varPending)&&!rb&&!lb&&!ed&&!fonWait()){fonLineUi(); return;}");
    expect(html).toContain("if(+j.version>base){if(tcfBusy())return; if(fonWait()&&fonBusy())return trialPoll(); trSave(null); location.reload(); return;}");
  });
  it("старт — из настройки страницы задания, строка — при каждой перерисовке плана; очередь без сцены — только по `force===true`", () => {
    expect(html).toMatch(/tcfInit\(\);[^\n]*\n  fonStart\(\);/);
    expect(html).toContain("planFoot(); fonLineUi();");
    expect(html).toContain("const pre=!!window.__preOnly||force===true;");   // `requestIdleCallback(mcQueue)` передаёт объект — он не «force»
  });
});
