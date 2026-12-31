import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { buyerIn, buyerTrackOn, recordBuyer } from "@/lib/usage/buyer";
import { usageStats } from "@/lib/usage/emit";
import { buyerTrackSwitch } from "@/lib/usage/tour-beacon";
import { MemoryUsageStore, type JobInfo } from "@/lib/usage/store";

// Z3181 (план Астры №077, О6): выключатель сбора по покупателю `USAGE_BUYER_TRACK` — три режима различаются:
//   «выключено» (пусто или пробелы) · «выбранные компании» (список id через запятую) · «общий режим» (`all`).
// Здесь они собраны в одну таблицу и проверены на трёх уровнях: маяк в странице (`buyerTrackSwitch`), отбор по компании (`buyerTrackOn`)
// и сама запись (`recordBuyer`, память процесса, без базы). Отдельные куски уже есть в usage-events / z149-s1-tour-beacon / usage-routes;
// этот файл держит различие режимов целиком и границы записи списка («p1,», пробелы, регистр, компания без id).

const JOB = "J".repeat(22);
const SID = "sidsidsid12345";
const T0 = new Date("2026-12-28T12:00:00Z");
const jobInfo = (o: Partial<JobInfo> = {}): JobInfo => ({ partnerId: "p1", isTest: false, staffId: 7, channel: "lk", status: "done", editKeyHash: null, open: true, ...o });

let store: MemoryUsageStore;
beforeEach(() => {
  store = new MemoryUsageStore();
  (globalThis as unknown as { __remlabUsage?: unknown }).__remlabUsage = store;
  store.jobs.set(JOB, jobInfo());
  usageStats.failed = 0; usageStats.written = 0; usageStats.lastError = "";
});
afterEach(() => vi.unstubAllEnvs());

const buy = (env?: Record<string, string | undefined>, sid = SID) => recordBuyer(buyerIn.parse({ job: JOB, sid, ev: "open" }), null, T0, env);

// Режимы: значение переменной → кто считается. `p1` — компания задания по умолчанию, `p2` — чужая, null — задание без компании.
type Rezhim = { imya: string; env: Record<string, string | undefined>; vkl: boolean; p1: boolean; p2: boolean; bezKompanii: boolean };
const REZHIMY: Rezhim[] = [
  { imya: "не задано", env: {}, vkl: false, p1: false, p2: false, bezKompanii: false },
  { imya: "пусто", env: { USAGE_BUYER_TRACK: "" }, vkl: false, p1: false, p2: false, bezKompanii: false },
  { imya: "только пробелы", env: { USAGE_BUYER_TRACK: "   " }, vkl: false, p1: false, p2: false, bezKompanii: false },
  { imya: "all", env: { USAGE_BUYER_TRACK: "all" }, vkl: true, p1: true, p2: true, bezKompanii: true },
  { imya: "all с пробелами", env: { USAGE_BUYER_TRACK: "  all " }, vkl: true, p1: true, p2: true, bezKompanii: true },
  { imya: "одна компания", env: { USAGE_BUYER_TRACK: "p1" }, vkl: true, p1: true, p2: false, bezKompanii: false },
  { imya: "список с пробелами", env: { USAGE_BUYER_TRACK: " p2 , p1 " }, vkl: true, p1: true, p2: true, bezKompanii: false },
  { imya: "чужая компания", env: { USAGE_BUYER_TRACK: "p9" }, vkl: true, p1: false, p2: false, bezKompanii: false },
  { imya: "all только в списке — это уже не all", env: { USAGE_BUYER_TRACK: "all,p2" }, vkl: true, p1: false, p2: true, bezKompanii: false },
  { imya: "регистр важен: «ALL» — это id компании, не общий режим", env: { USAGE_BUYER_TRACK: "ALL" }, vkl: true, p1: false, p2: false, bezKompanii: false },
];

describe("выключатель сбора: три режима различаются", () => {
  for (const r of REZHIMY) {
    it(`${r.imya}: маяк в странице ${r.vkl ? "есть" : "нет"}; компания p1 — ${r.p1}, p2 — ${r.p2}, без компании — ${r.bezKompanii}`, () => {
      expect(buyerTrackSwitch(r.env)).toBe(r.vkl);
      expect(buyerTrackOn("p1", r.env)).toBe(r.p1);
      expect(buyerTrackOn("p2", r.env)).toBe(r.p2);
      expect(buyerTrackOn(null, r.env)).toBe(r.bezKompanii);
    });

    it(`${r.imya}: запись события — свои компании пишутся, остальные молча «skipped»`, async () => {
      const got: Record<string, string> = {};
      for (const [k, p] of [["p1", "p1"], ["p2", "p2"], ["bezKompanii", null]] as const) {
        store.rows.length = 0;
        store.jobs.set(JOB, jobInfo({ partnerId: p }));
        got[k] = await buy(r.env);
        expect(store.rows).toHaveLength(got[k] === "written" ? 1 : 0);
      }
      expect(got).toEqual({ p1: r.p1 ? "written" : "skipped", p2: r.p2 ? "written" : "skipped", bezKompanii: r.bezKompanii ? "written" : "skipped" });
    });
  }

  it("различие реальное: три режима дают три разных набора записанных компаний", async () => {
    const naborov: string[] = [];
    for (const env of [{}, { USAGE_BUYER_TRACK: "p1" }, { USAGE_BUYER_TRACK: "all" }]) {
      const kto: string[] = [];
      for (const p of ["p1", "p2", null]) {
        store.jobs.set(JOB, jobInfo({ partnerId: p }));
        if ((await buy(env)) === "written") kto.push(String(p));
      }
      naborov.push(kto.join(","));
    }
    expect(naborov).toEqual(["", "p1", "p1,p2,null"]);   // выкл. · выбранные · общий режим
  });
});

describe("выключатель: границы", () => {
  it("маяк не вешается там, где запись всё равно не пойдёт: выключатель выкл. → отбор по компании никому не говорит «да»", () => {
    for (const p of ["p1", "p2", null, ""]) {
      for (const v of ["", " ", "\t", undefined]) expect([v, buyerTrackSwitch({ USAGE_BUYER_TRACK: v }), buyerTrackOn(p, { USAGE_BUYER_TRACK: v })]).toEqual([v, false, false]);
    }
  });

  it("список с пустыми местами («p1,» и «,,»): пустой id не делает «компанию без id» выбранной", () => {
    expect(buyerTrackOn("", { USAGE_BUYER_TRACK: "p1," })).toBe(false);
    expect(buyerTrackOn(null, { USAGE_BUYER_TRACK: "p1," })).toBe(false);
    expect(buyerTrackOn("", { USAGE_BUYER_TRACK: ",," })).toBe(false);
    expect(buyerTrackOn(null, { USAGE_BUYER_TRACK: ",," })).toBe(false);
    expect(buyerTrackOn("p1", { USAGE_BUYER_TRACK: "p1," })).toBe(true);
    expect(buyerTrackSwitch({ USAGE_BUYER_TRACK: ",," })).toBe(true);   // маяк есть, приём отбирает — так и задумано (tour-beacon.ts)
  });

  it("id компании сравнивается целиком, а не по куску: p1 не включает p10 и p", () => {
    expect(buyerTrackOn("p10", { USAGE_BUYER_TRACK: "p1" })).toBe(false);
    expect(buyerTrackOn("p", { USAGE_BUYER_TRACK: "p1" })).toBe(false);
    expect(buyerTrackOn("p1", { USAGE_BUYER_TRACK: "p10" })).toBe(false);
  });
});

describe("выключатель читается в момент вызова", () => {
  it("без явного env берётся process.env сейчас: выкл. → список → all → снова выкл. на одном и том же модуле", async () => {
    const itog: string[] = [];
    // у каждого вызова свой сеанс: то же событие того же сеанса — повтор, строка одна
    for (const [i, v] of ["", "p1", "p9", "all", ""].entries()) {
      vi.stubEnv("USAGE_BUYER_TRACK", v);
      itog.push(await buy(undefined, `sidsidsid1234${i}`));
    }
    expect(itog).toEqual(["skipped", "written", "skipped", "written", "skipped"]);
    expect(store.rows).toHaveLength(2);
  });

  it("явный env сильнее process.env в обе стороны", async () => {
    vi.stubEnv("USAGE_BUYER_TRACK", "all");
    expect(await buy({})).toBe("skipped");
    vi.stubEnv("USAGE_BUYER_TRACK", "");
    expect(await buy({ USAGE_BUYER_TRACK: "all" })).toBe("written");
  });

  it("выключено — ничего не пишется даже при открытом туре и верном задании; включено — но тур закрыт — тоже нет (выключатель не открывает закрытое)", async () => {
    expect(await buy({})).toBe("skipped");
    store.jobs.set(JOB, jobInfo({ open: false }));
    expect(await buy({ USAGE_BUYER_TRACK: "all" })).toBe("skipped");
    expect(store.rows).toHaveLength(0);
    expect(usageStats.failed).toBe(0);   // «выкл.» — не ошибка записи
  });
});
