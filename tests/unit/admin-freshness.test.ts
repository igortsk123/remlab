import { describe, expect, it } from "vitest";
import {
  CLOCK_SKEW_MS,
  FRESHNESS_LABEL,
  FRESHNESS_TONE,
  STALE_AFTER_H,
  allFresh,
  freshnessOf,
  freshnessOfSources,
  notFreshCount,
} from "@/lib/admin/freshness";
import { svezhestOf } from "@/lib/admin/magaziny/view";

// Z4248 (план Астры 57 № 1.4): свежесть данных на пульте. Ожидания записаны руками (минуты и часы от 2026-12-29 10:00 UTC), не считаются кодом.
const NOW = new Date("2026-12-29T10:00:00.000Z");
const NONE = { state: "net_dannyh", ageMs: null, last: null };

describe("свежесть одного источника: свежо / устарело", () => {
  it("час назад при пороге 3 ч — свежо, возраст 3 600 000 мс", () => {
    expect(freshnessOf("2026-12-29T09:00:00.000Z", 3, NOW)).toEqual({ state: "svezho", ageMs: 3_600_000, last: "2026-12-29T09:00:00.000Z" });
  });
  it("ровно на пороге (3 ч) — ещё свежо, на миллисекунду позже — устарело", () => {
    expect(freshnessOf("2026-12-29T07:00:00.000Z", 3, NOW)).toEqual({ state: "svezho", ageMs: 10_800_000, last: "2026-12-29T07:00:00.000Z" });
    expect(freshnessOf("2026-12-29T06:59:59.999Z", 3, NOW)).toEqual({ state: "ustarelo", ageMs: 10_800_001, last: "2026-12-29T06:59:59.999Z" });
  });
  it("товары магазинов: порог 26 ч — 26 ч ровно свежо, на миллисекунду больше устарело; фиды — 3 ч", () => {
    expect(STALE_AFTER_H).toEqual({ fidy: 3, tovary: 26 });
    expect(freshnessOf("2026-12-28T08:00:00.000Z", STALE_AFTER_H.tovary, NOW).state).toBe("svezho");
    expect(freshnessOf("2026-12-28T07:59:59.999Z", STALE_AFTER_H.tovary, NOW).state).toBe("ustarelo");
    expect(freshnessOf("2026-12-29T06:00:00.000Z", STALE_AFTER_H.fidy, NOW).state).toBe("ustarelo");
  });
  it("давний источник (двое суток назад, порог 24 ч) — устарело, возраст 172 800 000 мс", () => {
    expect(freshnessOf("2026-12-27T10:00:00.000Z", 24, NOW)).toEqual({ state: "ustarelo", ageMs: 172_800_000, last: "2026-12-27T10:00:00.000Z" });
  });
  it("время из базы («2026-12-29 09:00:00+00») и Date читаются так же, как ISO", () => {
    const want = { state: "svezho", ageMs: 3_600_000, last: "2026-12-29T09:00:00.000Z" };
    expect(freshnessOf("2026-12-29 09:00:00+00", 3, NOW)).toEqual(want);
    expect(freshnessOf(new Date("2026-12-29T09:00:00.000Z"), 3, NOW)).toEqual(want);
    expect(freshnessOf("2026-12-29T09:00:00.000Z", 3, NOW.getTime())).toEqual(want);
  });
});

describe("«нет данных» — отдельное состояние, не «свежо» и не «устарело»", () => {
  it("нет отметки (null, undefined, пустая строка) — нет данных", () => {
    for (const v of [null, undefined, ""]) expect(freshnessOf(v, 3, NOW)).toEqual(NONE);
  });
  it("отметка не время («вчера», «2026-13-45», сломанный Date) — нет данных", () => {
    for (const v of ["вчера", "2026-13-45", "not a date", new Date("xx")]) expect(freshnessOf(v, 3, NOW)).toEqual(NONE);
  });
  it("порог не задан или бессмысленный (null, undefined, 0, −3, NaN, бесконечность) — нет данных, а не «свежо»", () => {
    for (const h of [null, undefined, 0, -3, Number.NaN, Number.POSITIVE_INFINITY]) {
      const r = freshnessOf("2026-12-29T09:59:00.000Z", h, NOW);
      expect(r.state).toBe("net_dannyh");
      expect(r.last).toBe("2026-12-29T09:59:00.000Z");
    }
  });
  it("время из будущего: на 4 минуты — часы разошлись, свежо с возрастом 0; на 6 минут — недостоверно, нет данных", () => {
    expect(CLOCK_SKEW_MS).toBe(300_000);
    expect(freshnessOf("2026-12-29T10:04:00.000Z", 3, NOW)).toEqual({ state: "svezho", ageMs: 0, last: "2026-12-29T10:04:00.000Z" });
    expect(freshnessOf("2026-12-29T10:06:00.000Z", 3, NOW)).toEqual({ state: "net_dannyh", ageMs: null, last: "2026-12-29T10:06:00.000Z" });
  });
  it("«сейчас» не время — нет данных", () => {
    expect(freshnessOf("2026-12-29T09:00:00.000Z", 3, Number.NaN).state).toBe("net_dannyh");
    expect(freshnessOf("2026-12-29T09:00:00.000Z", 3, new Date("xx")).state).toBe("net_dannyh");
  });
  it("плашка «нет данных» серая, зелёной у неё быть не может; зелёная — только «свежо»", () => {
    expect(FRESHNESS_TONE).toEqual({ svezho: "success", ustarelo: "warning", net_dannyh: "gray" });
    expect(FRESHNESS_LABEL).toEqual({ svezho: "Свежо", ustarelo: "Устарело", net_dannyh: "Нет данных" });
  });
});

describe("несколько источников пульта", () => {
  const rows = freshnessOfSources(
    [
      { id: "magaziny", label: "Магазины", last: "2026-12-29T09:30:00.000Z", staleAfterH: 3 },
      { id: "zagruzki", label: "Загрузки", last: "2026-12-27T10:00:00.000Z", staleAfterH: 24 },
      { id: "konveyer", label: "Конвейер", last: null, staleAfterH: undefined },
    ],
    NOW,
  );
  it("порядок как на входе, у каждого своё состояние, подпись и порог сохранены", () => {
    expect(rows.map((r) => [r.id, r.label, r.state, r.staleAfterH])).toEqual([
      ["magaziny", "Магазины", "svezho", 3],
      ["zagruzki", "Загрузки", "ustarelo", 24],
      ["konveyer", "Конвейер", "net_dannyh", null],
    ]);
    expect(rows[0]!.ageMs).toBe(1_800_000);
    expect(rows[2]!.ageMs).toBeNull();
  });
  it("«всё свежо» — только когда источники есть и все свежи; пустой список и любой не-свежий — нет", () => {
    expect(allFresh([])).toBe(false);
    expect(allFresh(rows)).toBe(false);
    expect(allFresh(rows.slice(0, 1))).toBe(true);
    expect(allFresh([rows[0]!, rows[2]!])).toBe(false);
    expect(allFresh([rows[0]!, rows[1]!])).toBe(false);
  });
  it("считает не свежие: устаревшие и без данных вместе — 2 из 3", () => {
    expect(notFreshCount(rows)).toBe(2);
    expect(notFreshCount(rows.slice(0, 1))).toBe(0);
    expect(notFreshCount([])).toBe(0);
  });
});

describe("совпадает с действующим правилом магазинов (svezhestOf): «не свежо» там — это «устарел»", () => {
  const nowMs = NOW.getTime();
  const cases: [string | null, boolean][] = [
    ["2026-12-29T09:00:00.000Z", false],
    ["2026-12-29T07:00:00.000Z", false],
    ["2026-12-29T06:59:59.999Z", true],
    ["2026-12-28T10:00:00.000Z", true],
    [null, true],
    ["мусор", true],
  ];
  it.each(cases)("фиды %s → устарел=%s в обоих правилах", (iso, stale) => {
    expect(svezhestOf(iso, undefined, nowMs).ustarel).toBe(stale);
    expect(freshnessOf(iso, STALE_AFTER_H.fidy, NOW).state !== "svezho").toBe(stale);
  });
  it("отличие одно: у svezhestOf «нет файла» и «устарел» — один флаг, здесь нет данных — своё состояние", () => {
    expect(freshnessOf(null, STALE_AFTER_H.fidy, NOW).state).toBe("net_dannyh");
    expect(freshnessOf("2026-12-28T10:00:00.000Z", STALE_AFTER_H.fidy, NOW).state).toBe("ustarelo");
  });
});
