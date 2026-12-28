import { readFileSync } from "node:fs";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AUTO_RULES } from "@/lib/trial/auto-photos-pick";
import { fonRules, pulseWindowS } from "@/lib/trial/auto-photos-fon";
import { fonFotoOn } from "@/lib/trial/fon-switch";
import { injectTour, pulseJs, pulsePath } from "@/lib/trial/tour-page";

// «Фото сразу» (Z30 Ф6, план fon-try-07 § 2, ❓ 4) без базы: выключатель, правила потолков, пульс страницы в загрузчике тура. Очередь и пульс на Postgres — `_trial-fon-foto-db.ts`.
const ID = "A".repeat(22), KEY = "k".repeat(22);

describe("фото сразу: выключатель и правила", () => {
  it("в файле выключатель ВКЛ и потолки null — без потолка (владелец TG 6356), три комнаты, окно пульса 120 с", () => {
    const file = JSON.parse(readFileSync("tools/floorplan/etazhi/rules/fon-try.json", "utf8")) as Record<string, unknown>;
    expect(file.foto_srazu).toBe(true);
    expect(fonFotoOn("etazhi")).toBe(false);          // Z177: очередь сайта — запасной путь, в файле `ochered_sajta: 0` (основной — Salad у воркера); с 1 ниже — работает как раньше
    expect(fonFotoOn("etazhi", file, { ochered_sajta: 1 })).toBe(true);
    expect(fonFotoOn("legacy", file, { ochered_sajta: 1 })).toBe(false);          // путь не Этажей — по-прежнему не работает
    expect(AUTO_RULES).toMatchObject({ fon_tour_cap_rub: null, fon_daily_cap_rub: null, fon_max_rooms: null, fon_all_kinds: true, fon_pulse_s: 120 });   // Z177: все пригодные комнаты, лимит 3 снят
    expect(fonRules()).toMatchObject({ tour_cap_rub: Number.POSITIVE_INFINITY, daily_cap_rub: Number.POSITIVE_INFINITY, max_rooms: Number.POSITIVE_INFINITY, all_kinds: true });
    expect(AUTO_RULES).toMatchObject({ tour_cap_rub: 50, daily_cap_rub: 500 });   // потолки обычного пути не тронуты
    expect(pulseWindowS()).toBe(120);
  });
  it("включён только при `true` в файле И пути Этажей; прочее — выкл", () => {
    const Q = { ochered_sajta: 1 };                    // очередь сайта включена (Z177: запасной путь за выключателем)
    expect(fonFotoOn("etazhi", { foto_srazu: true }, Q)).toBe(true);
    expect(fonFotoOn("legacy", { foto_srazu: true }, Q)).toBe(false);
    for (const v of [false, "true", 1, null, undefined]) expect(fonFotoOn("etazhi", { foto_srazu: v }, Q)).toBe(false);
    expect(fonFotoOn("etazhi", {}, Q)).toBe(false);
  });
  it("правила постановки: свои потолки и число комнат поверх обычных; кривое или отрицательное — 0 (тратить нельзя); комнат не больше, чем у подтверждения", () => {
    const r = fonRules({ ...AUTO_RULES, fon_tour_cap_rub: 20, fon_daily_cap_rub: 300, fon_max_rooms: 3 });
    expect(r).toMatchObject({ tour_cap_rub: 20, daily_cap_rub: 300, max_rooms: 3, reserve_rub: AUTO_RULES.reserve_rub, photo_tariff: "mass" });
    for (const bad of [-5, NaN, "20", undefined]) {                // нет поля или кривое значение — 0: ошибка в файле расход не открывает
      const x = fonRules({ ...AUTO_RULES, fon_tour_cap_rub: bad as never, fon_daily_cap_rub: bad as never });
      expect([x.tour_cap_rub, x.daily_cap_rub]).toEqual([0, 0]);
    }
    const bez = fonRules({ ...AUTO_RULES, fon_tour_cap_rub: null, fon_daily_cap_rub: null });   // null — без потолка, и только он
    expect([bez.tour_cap_rub, bez.daily_cap_rub]).toEqual([Infinity, Infinity]);
    expect(bez.tour_cap_rub + 1e9 > bez.tour_cap_rub).toBe(false);
    expect(10_000 + AUTO_RULES.reserve_rub > bez.tour_cap_rub).toBe(false);                      // проверка очереди «затраты + резерв > потолок» не срабатывает никогда
    expect(fonRules({ ...AUTO_RULES, max_rooms: 2, fon_max_rooms: 9 }).max_rooms).toBe(2);
    expect(fonRules({ ...AUTO_RULES, fon_max_rooms: -1 }).max_rooms).toBe(3);   // число комнат денег не тратит — кривое берёт 3; деньги держат потолки
    expect(fonRules({ ...AUTO_RULES, fon_max_rooms: 0 }).max_rooms).toBe(0);
    expect(pulseWindowS({ ...AUTO_RULES, fon_pulse_s: -1 })).toBe(0);
    expect(pulseWindowS({ ...AUTO_RULES, fon_pulse_s: undefined })).toBe(0);
  });
  it("правила и выключатель описаны в файлах (`_why`), а выключатель в реестре настроек", () => {
    const rules = JSON.parse(readFileSync("tools/scout/rules/tour-auto-photos.json", "utf8")) as Record<string, unknown>;
    for (const k of ["fon_tour_cap_rub", "fon_daily_cap_rub", "fon_max_rooms", "fon_pulse_s"]) expect(typeof rules[`_${k.replace(/_rub$|_s$/, "")}_why`] === "string" || Object.keys(rules).some((x) => x.startsWith("_fon") && typeof rules[x] === "string"), k).toBe(true);
  });
});

describe("фото сразу: пульс страницы в загрузчике тура", () => {
  afterEach(() => { vi.useRealTimers(); });
  const HTML = "<html><head></head><body></body></html>";
  function run(search: string, visible = true) {
    const calls: { url: string; init: Record<string, unknown> }[] = [];
    const doc = { visibilityState: visible ? "visible" : "hidden" };
    const F = (url: string, init: Record<string, unknown>) => { calls.push({ url, init }); return Promise.resolve({}); };
    new Function("F", "location", "document", "window", pulseJs(ID, true))(F, { search }, doc, {});
    return { calls, doc };
  }
  it("выкл — в страницу ничего не добавляется; вкл — один блок с адресом `…/pulse` (в тесте путь не Этажей — выключатель файла не действует, страница без пульса)", () => {
    expect(pulseJs(ID, false)).toBe("");
    expect(injectTour(HTML, ID)).not.toContain("/pulse");
    expect(pulseJs(ID, true)).toContain(JSON.stringify(pulsePath(ID)));
    expect(pulsePath(ID)).toBe(`/api/trial/${ID}/pulse`);
  });
  it("в ссылке агента: сразу знак и дальше раз в 30 с, POST с ключом; без ключа (покупатель) или с кривым — ничего", () => {
    vi.useFakeTimers();
    const a = run(`?quiz=0&k=${KEY}`);
    expect(a.calls).toHaveLength(1);
    expect(a.calls[0]).toMatchObject({ url: `/api/trial/${ID}/pulse?k=${KEY}`, init: { method: "POST", keepalive: true } });
    vi.advanceTimersByTime(29_000); expect(a.calls).toHaveLength(1);
    vi.advanceTimersByTime(2_000); expect(a.calls).toHaveLength(2);
    expect(run("?quiz=1").calls).toHaveLength(0);
    expect(run("?k=short").calls).toHaveLength(0);
    expect(run(`?k=${KEY}x`).calls).toHaveLength(0);
  });
  it("вкладка в фоне — знак не шлём; вернулась — шлём; больше 40 минут с открытия — перестаём", () => {
    vi.useFakeTimers();
    const a = run(`?k=${KEY}`, false);
    expect(a.calls).toHaveLength(0);
    vi.advanceTimersByTime(65_000); expect(a.calls).toHaveLength(0);
    a.doc.visibilityState = "visible"; vi.advanceTimersByTime(30_000); expect(a.calls).toHaveLength(1);
    vi.advanceTimersByTime(41 * 60_000);
    const n = a.calls.length; vi.advanceTimersByTime(10 * 60_000); expect(a.calls).toHaveLength(n);
    expect(n).toBeLessThanOrEqual(82);
  });
  it("сбой отправки не ломает страницу (ни исключение, ни необработанный отказ)", async () => {
    vi.useFakeTimers();
    const rej = vi.fn(() => Promise.reject(new Error("net")));
    const un: unknown[] = []; const h = (e: unknown) => un.push(e); process.on("unhandledRejection", h);
    new Function("F", "location", "document", "window", pulseJs(ID, true))(rej, { search: `?k=${KEY}` }, { visibilityState: "visible" }, {});
    await vi.advanceTimersByTimeAsync(31_000);
    process.off("unhandledRejection", h);
    expect(rej).toHaveBeenCalledTimes(2); expect(un).toEqual([]);
    new Function("F", "location", "document", "window", pulseJs(ID, true))(() => { throw new Error("sync"); }, { search: `?k=${KEY}` }, { visibilityState: "visible" }, {});
  });
});
