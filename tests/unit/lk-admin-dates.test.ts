import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { MONTHS, fmtDate, fmtDateTime, fmtDay } from "@/lib/admin/dates";
import { fmtDate as cardDate } from "@/lib/admin/card-view";
import { mailLabel } from "@/lib/admin/partners-view";
import { fmtDateTime as uploadsDateTime } from "@/lib/admin/uploads-view";

// ❓59: «Админ» — по Лондону, внутри всех его экранов один вид даты (раньше «Отправлено сент.» из Intl и «сен» рядом).
describe("даты «Админа» — один вид, по Лондону", () => {
  it("значения: «23 дек», «23 дек, 14:20», «23 дек 2027»; в 23:30 UTC летом уже следующий день по Лондону", () => {
    expect(fmtDay("2026-12-23T14:20:00Z")).toBe("23 дек");
    expect(fmtDateTime("2026-12-23T14:20:00Z")).toBe("23 дек, 14:20");
    expect(fmtDate("2027-12-23T14:20:00Z")).toBe("23 дек 2027");
    expect(fmtDay("2026-07-01T23:30:00Z")).toBe("2 июл");
  });
  it("все 12 месяцев — трёхбуквенные (сен, мая), как в кабинете партнёра", () => {
    for (let m = 1; m <= 12; m++) expect(fmtDay(`2026-${String(m).padStart(2, "0")}-15T12:00:00Z`)).toBe(`15 ${MONTHS[m - 1]}`);
  });
  it("карточка, «Партнёры» и «Загрузки» берут тот же формат: один момент — те же день и месяц", () => {
    const iso = "2026-09-05T10:00:00Z";
    expect(cardDate(iso)).toBe(fmtDate(iso));
    expect(uploadsDateTime(iso)).toBe(fmtDateTime(iso));
    expect(mailLabel(true, iso)).toBe("Отправлено 5 сен");
  });
  it("в «Админе» нет своих форматов даты (Intl/toLocale) вне lib/admin/dates.ts", () => {
    for (const f of ["lib/admin/uploads-view.ts", "lib/admin/card-view.ts", "lib/admin/partners-view.ts"]) {
      expect(readFileSync(f, "utf8"), f).not.toMatch(/DateTimeFormat|toLocaleDateString|toLocaleString/);
    }
  });
});
