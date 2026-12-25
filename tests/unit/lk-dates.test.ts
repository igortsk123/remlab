import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { MONTHS, fmtCreated, fmtDate, fmtDay, fmtIsoDay, fmtStamp } from "@/lib/lk/dates";
import { resetLabel, shortDate } from "@/lib/lk/limit-view";
import * as plans from "@/lib/lk/plans-view";

// Правка 1 вердикта d1 (a1 25.12): даты кабинета — один вид на всех экранах. Один файл `lib/lk/dates.ts`, остальные его берут.
describe("даты кабинета — один вид", () => {
  it("значения: «23 дек», «23 дек, 14:20», «22 янв 2027», «24 дек 2026, 19:32», «1 янв»", () => {
    expect(fmtDay("2026-12-23T14:20:00Z")).toBe("23 дек");
    expect(fmtCreated("2026-12-23T11:20:00Z")).toBe("23 дек, 14:20");
    expect(fmtDate("2027-01-22T10:00:00Z")).toBe("22 янв 2027");
    expect(fmtStamp("2026-12-24T16:32:00Z")).toBe("24 дек 2026, 19:32");
    expect(fmtIsoDay("2027-01-01")).toBe("1 янв");
  });
  it("все месяцы — трёхбуквенные, май — «мая» (не «сент.», не «января»)", () => {
    for (let m = 1; m <= 12; m++) {
      const iso = `2026-${String(m).padStart(2, "0")}-15T12:00:00Z`;
      expect(fmtDay(iso)).toBe(`15 ${MONTHS[m - 1]}`);
      expect(fmtIsoDay(iso.slice(0, 10))).toBe(`15 ${MONTHS[m - 1]}`);
    }
    expect(fmtDay("2026-09-15T12:00:00Z")).toBe("15 сен");
    expect(fmtDay("2026-05-15T12:00:00Z")).toBe("15 мая");
  });
  it("экраны «Лимит», «Задания», «Ключи» берут те же функции: один момент — одинаковые день и месяц", () => {
    const iso = "2026-09-05T10:00:00Z";
    expect(shortDate(iso)).toBe(fmtDay(iso));
    expect(plans.fmtCreated(iso)).toBe(fmtCreated(iso));
    expect(plans.fmtDate(iso)).toBe(fmtDate(iso));
    expect(plans.fmtStamp(iso)).toBe(fmtStamp(iso));
    expect(resetLabel("2027-01-01")).toBe(fmtIsoDay("2027-01-01"));
    expect(shortDate(iso)).toBe("5 сен");
  });
  it("в экранах кабинета нет своих форматов даты (Intl/toLocale…) — только `lib/lk/dates.ts`", () => {
    for (const f of ["components/lk/LimitView.tsx", "components/lk/PlansView.tsx", "components/lk/KeysView.tsx", "lib/lk/limit-view.ts", "lib/lk/plans-view.ts"]) {
      const t = readFileSync(f, "utf8").replace(/const MONTH = new Intl\.DateTimeFormat\("ru-RU", \{ month: "long", timeZone: "Europe\/Moscow" \}\);/, "");
      expect(t, f).not.toMatch(/DateTimeFormat|toLocaleDateString|toLocaleString|toLocaleTimeString/);
    }
  });
});
