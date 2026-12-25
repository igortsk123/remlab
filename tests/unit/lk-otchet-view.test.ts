import { describe, expect, it } from "vitest";
import { buildReport, csvOf, defaultPeriod, keyTitle, validDay, validPeriod, type ReportRow } from "@/lib/lk/otchet-view";
import { STAFF_MAX } from "@/lib/lk/staff";
import { STAFF_ERRORS, STAFF_MAX_VIEW } from "@/lib/lk/staff-view";
import { STAFF_STATUS } from "@/lib/lk/staff";

// Z134, этап 2: чистые функции отчёта (период по Москве, CSV для акта) и согласованность экрана «Сотрудники» с сервером. База не нужна.

const row = (o: Partial<ReportRow>): ReportRow => ({ office: "", key: "Ключ", keyActive: true, plans: 0, extends: 0, ...o });

describe("отчёт: период и выгрузка", () => {
  it("день — настоящая дата календаря; период — не перевёрнутый и не длиннее 366 дней", () => {
    expect(validDay("2026-12-31")).toBe("2026-12-31");
    for (const bad of ["2026-02-30", "2026-13-01", "26-12-31", "2026-12-31T00:00", "", null, 5]) expect(validDay(bad), String(bad)).toBeNull();
    expect(validPeriod("2026-12-01", "2026-12-31")).toEqual({ from: "2026-12-01", to: "2026-12-31" });
    expect(validPeriod("2026-12-01", "2026-12-01")).toEqual({ from: "2026-12-01", to: "2026-12-01" });
    expect(validPeriod("2026-12-31", "2026-12-01")).toBeNull();
    expect(validPeriod("2026-01-01", "2026-12-31")).not.toBeNull();            // 365 дней
    expect(validPeriod("2024-01-01", "2024-12-31")).not.toBeNull();            // 366 дней (високосный)
    expect(validPeriod("2025-12-30", "2026-12-31")).toBeNull();                // 367
  });

  it("период по умолчанию — месяц по Москве: в 23:30 по Гринвичу 31 декабря в Москве уже январь", () => {
    expect(defaultPeriod(new Date("2026-12-15T10:00:00Z"))).toEqual({ from: "2026-12-01", to: "2026-12-15" });
    expect(defaultPeriod(new Date("2026-12-31T23:30:00Z"))).toEqual({ from: "2027-01-01", to: "2027-01-01" });
  });

  it("строки: офисы по алфавиту, «без офиса» последним; итоги; отозванный ключ и ключ без записи подписаны", () => {
    const rep = buildReport("2026-12-01", "2026-12-31", [
      row({ office: "", key: "Старый", keyActive: false, plans: 1 }),
      row({ office: "b", plans: 2 }),
      row({ office: "a", key: null, plans: 3, extends: 1 }),
    ]);
    expect(rep.rows.map((r) => r.office)).toEqual(["a", "b", ""]);
    expect([rep.totalPlans, rep.totalExtends]).toEqual([6, 1]);
    expect(keyTitle(rep.rows[2]!)).toBe("Старый (отозван)");
    expect(keyTitle(rep.rows[0]!)).toBe("ключ не указан");
  });

  it("CSV: BOM, «;», шапка, итого; кавычки и «;» экранируются; формула в начале ячейки не исполняется", () => {
    const csv = csvOf(buildReport("2026-12-01", "2026-12-31", [row({ office: "o;1", key: '=1+1"x"', plans: 2, extends: 1 })]));
    expect(csv.startsWith("\uFEFF")).toBe(true);
    expect(csv.split("\r\n")).toEqual([
      "\uFEFFПланировки за период 01.12.2026 – 31.12.2026 (по Москве)",
      "Офис;Ключ;Планировок;Продлений тура;Списано из пакета",
      '"o;1";"\'=1+1""x""";2;1;3',
      "Итого;;2;1;3",
      "",
    ]);
  });
});

describe("сотрудники: экран и сервер согласованы", () => {
  it("предел один и тот же; у каждого кода отказа ручки есть человеческий текст", () => {
    expect(STAFF_MAX).toBe(STAFF_MAX_VIEW);
    for (const code of Object.keys(STAFF_STATUS)) expect(STAFF_ERRORS[code], code).toBeTruthy();
    for (const code of ["forbidden", "unauthorized", "rate", "server"]) expect(STAFF_ERRORS[code], code).toBeTruthy();
  });
});
