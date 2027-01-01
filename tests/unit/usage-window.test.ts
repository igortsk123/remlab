import { describe, expect, it } from "vitest";
import { MAX_WINDOW_DAYS, windowOf, type Win } from "@/lib/usage/scope";
import { DEFAULT_FILTERS, PERIODS, queryOf } from "@/lib/usage/admin-view";

// Z4061, план Астры №83 (О6 «Использование, ссылки, отчёты»): период отчёта. `windowOf` (lib/usage/scope.ts) — ОДНА функция окна для обоих отчётов
// (кабинет компании `partner-report.ts` и владелец `admin-report.ts`); окно — [from, to): `from` включительно, `to` — исключающая граница, то есть полночь ПОСЛЕ последнего дня.
// Без базы и сети: часы подставляются параметром `now`. Ожидания записаны руками (даты из календаря), а не вычислены тем же кодом.

const DAY = 86_400_000;
const NOW = new Date("2026-12-28T12:00:00Z");
const iso = (d: Date) => d.toISOString();
const days = (w: Win) => (w.to.getTime() - w.from.getTime()) / DAY;
/** Запись попадает в отчёт так же, как в SQL `scopeWhere`: created_at >= from и created_at < to. */
const inside = (ts: string, w: Win) => new Date(ts).getTime() >= w.from.getTime() && new Date(ts).getTime() < w.to.getTime();
/** Подпись периода в ответе отчётов («с … по …»): одна и та же формула в partner-report.ts и admin-report.ts. */
const shown = (w: Win) => ({ from: iso(w.from).slice(0, 10), to: iso(new Date(w.to.getTime() - 1)).slice(0, 10) });

describe("окно отчёта: по умолчанию", () => {
  it("без дат — 30 суток до «сейчас»; правая граница сразу за «сейчас» (запись этой секунды видна)", () => {
    const w = windowOf(null, null, NOW);
    expect(iso(w.to)).toBe("2026-12-28T12:00:00.001Z");
    expect(iso(w.from)).toBe("2026-11-28T12:00:00.001Z");
    expect(days(w)).toBe(30);
    expect(inside("2026-12-28T12:00:00.000Z", w)).toBe(true);
    expect(inside("2026-11-28T12:00:00.000Z", w)).toBe(false);
  });

  it("пустое, пробельное, в другом формате и «почти дата» — то же, что нет даты", () => {
    const base = windowOf(null, null, NOW);
    for (const bad of [undefined, "", " ", "2026-12-01 ", " 2026-12-01", "2026/12/01", "01.12.2026", "2026-1-1", "2026-12-1", "2026-12-01T00:00", "20261201", "вчера", "2026-12-01;drop"]) {
      expect(windowOf(bad, bad, NOW), JSON.stringify(bad)).toEqual(base);
    }
  });

  it("только «с» — до «сейчас»; только «по» — 30 суток назад от конца того дня", () => {
    const a = windowOf("2026-12-20", null, NOW);
    expect([iso(a.from), iso(a.to)]).toEqual(["2026-12-20T00:00:00.000Z", "2026-12-28T12:00:00.001Z"]);
    const b = windowOf(null, "2026-12-10", NOW);
    expect([iso(b.from), iso(b.to)]).toEqual(["2026-11-11T00:00:00.000Z", "2026-12-11T00:00:00.000Z"]);
  });
});

describe("окно отчёта: границы дней", () => {
  it("«по» включает весь последний день: граница — полночь следующего дня", () => {
    const w = windowOf("2026-12-01", "2026-12-10", NOW);
    expect([iso(w.from), iso(w.to)]).toEqual(["2026-12-01T00:00:00.000Z", "2026-12-11T00:00:00.000Z"]);
    expect(days(w)).toBe(10);
    expect(inside("2026-12-01T00:00:00.000Z", w)).toBe(true);
    expect(inside("2026-11-30T23:59:59.999Z", w)).toBe(false);
    expect(inside("2026-12-10T23:59:59.999Z", w)).toBe(true);
    expect(inside("2026-12-11T00:00:00.000Z", w)).toBe(false);
  });

  it("один день: «с» = «по» — ровно сутки", () => {
    const w = windowOf("2026-12-15", "2026-12-15", NOW);
    expect([iso(w.from), iso(w.to)]).toEqual(["2026-12-15T00:00:00.000Z", "2026-12-16T00:00:00.000Z"]);
    expect(days(w)).toBe(1);
  });

  it("границы через конец месяца, года и 29 февраля считаются по календарю", () => {
    expect(days(windowOf("2026-12-30", "2027-01-02", new Date("2027-01-05T00:00:00Z")))).toBe(4);
    expect(iso(windowOf("2027-12-31", "2027-12-31", new Date("2028-01-05T00:00:00Z")).to)).toBe("2028-01-01T00:00:00.000Z");
    expect(iso(windowOf("2028-02-28", "2028-02-29", new Date("2028-03-05T00:00:00Z")).to)).toBe("2028-03-01T00:00:00.000Z");
    expect(iso(windowOf("2027-02-28", "2027-02-28", new Date("2027-03-05T00:00:00Z")).to)).toBe("2027-03-01T00:00:00.000Z");
  });

  it("подпись периода: с первого дня по последний включительно, как её показывают оба отчёта", () => {
    expect(shown(windowOf("2026-12-01", "2026-12-10", NOW))).toEqual({ from: "2026-12-01", to: "2026-12-10" });
    expect(shown(windowOf("2026-12-15", "2026-12-15", NOW))).toEqual({ from: "2026-12-15", to: "2026-12-15" });
    expect(shown(windowOf(null, null, NOW))).toEqual({ from: "2026-11-28", to: "2026-12-28" });
  });

  it("«по» позже сегодняшнего дня не уводит окно в будущее дальше, чем на сутки от «сейчас»", () => {
    for (const to of ["2026-12-29", "2026-12-31", "2027-06-01", "2099-01-01"]) {
      const w = windowOf("2026-12-20", to, NOW);
      expect(w.to.getTime(), to).toBeLessThanOrEqual(NOW.getTime() + DAY);
      expect(w.to.getTime(), to).toBeGreaterThanOrEqual(NOW.getTime());
    }
    // «по» = сегодня: целый сегодняшний день, как у любого другого дня
    expect(iso(windowOf("2026-12-20", "2026-12-28", NOW).to)).toBe("2026-12-29T00:00:00.000Z");
  });

  it("«с» позже «по» — не пустое окно, а сутки, оканчивающиеся «по»; «с» в будущем — то же правило", () => {
    const w = windowOf("2026-12-20", "2026-12-10", NOW);
    expect([iso(w.from), iso(w.to)]).toEqual(["2026-12-10T00:00:00.000Z", "2026-12-11T00:00:00.000Z"]);
    const f = windowOf("2027-03-01", null, NOW);
    expect(f.from.getTime()).toBeLessThan(f.to.getTime());
    expect(days(f)).toBe(1);
    expect(iso(f.to)).toBe("2026-12-28T12:00:00.001Z");
  });
});

describe("окно отчёта: предел периода", () => {
  it("предел — 92 суток, и это число записано в одном месте", () => {
    expect(MAX_WINDOW_DAYS).toBe(92);
  });

  it("ровно 92 дня (включая оба крайних) — как просили, ничего не срезано; 93 — срезаны до 92 с начала", () => {
    const ok = windowOf("2026-09-27", "2026-12-27", NOW); // 27 сен … 27 дек включительно = 92 суток
    expect(days(ok)).toBe(92);
    expect(iso(ok.from)).toBe("2026-09-27T00:00:00.000Z");
    const cut = windowOf("2026-09-26", "2026-12-27", NOW); // 93 суток
    expect(days(cut)).toBe(92);
    expect(iso(cut.from)).toBe("2026-09-27T00:00:00.000Z"); // срезано начало, конец остался
    expect(iso(cut.to)).toBe("2026-12-28T00:00:00.000Z");
  });

  it("очень длинный период (с 2020 года, год назад) — те же 92 суток, конец не двигается", () => {
    for (const from of ["2020-01-01", "2025-12-28", "2000-01-01"]) {
      const w = windowOf(from, "2026-12-28", NOW);
      expect(days(w), from).toBe(92);
      expect(iso(w.to), from).toBe("2026-12-29T00:00:00.000Z");
    }
  });

  it("предел один и тот же при любом «по»: явная дата, сегодня, будущая, не задана", () => {
    for (const to of ["2026-12-10", "2026-12-28", "2027-05-01", null]) {
      expect(days(windowOf("2020-01-01", to, NOW)), String(to)).toBe(92);
    }
    // «по» не задана: 92 суток до «сейчас» (+1 мс)
    const w = windowOf("2020-01-01", null, NOW);
    expect(iso(w.to)).toBe("2026-12-28T12:00:00.001Z");
    expect(iso(w.from)).toBe("2026-09-27T12:00:00.001Z");
  });

  it("кнопки «7 / 30 / 90 дней» обоих экранов дают окна ровно такой длины — предел их не режет", () => {
    expect(PERIODS.map((p) => p.days)).toEqual([7, 30, 90]);
    expect(Math.max(...PERIODS.map((p) => p.days))).toBeLessThanOrEqual(MAX_WINDOW_DAYS);
    const now = new Date("2026-12-28T09:30:00Z");
    for (const p of PERIODS) {
      // администратор: запрос строит queryOf; кабинет компании строит те же from/to по формуле «days − 1 дней назад … сегодня» (UsagePartnerView.tsx)
      const q = new URLSearchParams(queryOf({ ...DEFAULT_FILTERS, days: p.days }, now));
      const w = windowOf(q.get("from"), q.get("to"), now);
      expect(days(w), `${p.days} дней, экран админа`).toBe(p.days);
      const cabFrom = new Date(now.getTime() - (p.days - 1) * DAY).toISOString().slice(0, 10);
      expect(q.get("from"), `${p.days}: from у обоих экранов`).toBe(cabFrom);
      expect(q.get("to")).toBe("2026-12-28");
      expect(shown(w).to, `${p.days}: последний день — сегодня`).toBe("2026-12-28");
    }
  });
});

describe("окно отчёта: кривой ввод и общие свойства", () => {
  it("на сетке дат окно всегда непустое (from < to) и не длиннее предела; конец не раньше начала суток «по» и не позже «сейчас + сутки»", () => {
    const grid = [null, "2019-01-01", "2026-09-01", "2026-12-01", "2026-12-28", "2026-12-29", "2027-06-01", "2026-12-28T00:00"];
    for (const f of grid) {
      for (const t of grid) {
        const w = windowOf(f, t, NOW);
        const tag = `${f} → ${t}`;
        expect(w.from.getTime(), tag).toBeLessThan(w.to.getTime());
        expect(days(w), tag).toBeLessThanOrEqual(MAX_WINDOW_DAYS);
        expect(w.to.getTime(), tag).toBeLessThanOrEqual(NOW.getTime() + DAY);
      }
    }
  });

  it("результат зависит только от входных: вызов не меняет переданные «сейчас», повтор даёт то же", () => {
    const now = new Date(NOW.getTime());
    const a = windowOf("2026-12-01", "2026-12-10", now);
    const b = windowOf("2026-12-01", "2026-12-10", now);
    expect(a).toEqual(b);
    expect(now.getTime()).toBe(NOW.getTime());
    a.from.setTime(0);
    expect(windowOf("2026-12-01", "2026-12-10", now).from.getTime()).not.toBe(0);
  });

  // ❗ Расхождение кода с его же замыслом (найдено при приёмке Z4061): строка похожа на дату («ГГГГ-ММ-ДД»), но такого дня нет.
  // `new Date("2026-13-01T00:00:00Z")` — Invalid Date, а `day()` не считает его «нет даты»: окно получается из NaN, и `scopeWhere` падает на `toISOString()` (RangeError → ответ 500).
  // Правильно — так же, как со всеми прочими кривыми строками: считать даты не заданными. Пока код не починен, тест помечен `fails`; когда починят, он станет красным — убрать `.fails`.
  it.fails("несуществующий месяц или день («2026-13-01», «2026-00-10», «2026-12-32») — как нет даты, а не окно из «Invalid Date»", () => {
    const base = windowOf(null, null, NOW);
    for (const bad of ["2026-13-01", "2026-00-10", "2026-12-32", "2026-12-00"]) {
      expect(windowOf(bad, bad, NOW), bad).toEqual(base);
      expect(() => windowOf("2026-12-01", bad, NOW).to.toISOString(), bad).not.toThrow();
    }
  });
});
