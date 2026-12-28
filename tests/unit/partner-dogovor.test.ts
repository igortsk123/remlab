import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { NO_CONTRACT, dogovorOf, osnovanieDogovora } from "@/lib/partner/dogovor";

// Правило «без договора счёт и подписку не оформляем» (Z179): условие одно, в `lib/partner/dogovor.ts`.

describe("dogovorOf — единственное условие правила", () => {
  it("номер пуст, пробелы, нет — договора нет (null)", () => {
    for (const no of [null, undefined, "", "   ", "\t\n"]) expect(dogovorOf(no, "2026-12-25")).toBeNull();
  });
  it("дата без номера — не договор", () => {
    expect(dogovorOf("", "2026-12-25")).toBeNull();
  });
  it("номер есть — договор; дата необязательна, основание — готовая строка для счёта", () => {
    expect(dogovorOf("12/2026", "2026-12-25")).toEqual({ no: "12/2026", date: "2026-12-25", osnovanie: "Договор № 12/2026 от 25 декабря 2026 г." });
    expect(dogovorOf(" 5/2026 ", null)).toEqual({ no: "5/2026", date: null, osnovanie: "Договор № 5/2026" });
  });
  it("osnovanieDogovora — прежний вид строки; пустой номер — null", () => {
    expect(osnovanieDogovora("РЛ-17", "2026-12-10")).toBe("Договор № РЛ-17 от 10 декабря 2026 г.");
    expect(osnovanieDogovora("", "2026-12-10")).toBeNull();
  });
  it("код отказа один и тот же для «Пополнить» и подписки", () => {
    expect(NO_CONTRACT).toBe("no_contract");
  });
});

// Страж «одно место»: там, где оформляют счёт или подписку, своего «если номер пуст» быть не должно — только `dogovorOf` / `dogovorPartnera`.
const ROOT = process.cwd();
const src = (f: string) => readFileSync(path.join(ROOT, f), "utf8");
const USERS = ["lib/lk/limit.ts", "lib/subscription/repo.ts"];   // «Пополнить», заявка на подписку и её месячный счёт

describe("страж: правило не копируется", () => {
  it.each(USERS)("%s берёт решение у dogovorOf/dogovorPartnera", (f) => {
    const t = src(f);
    expect(t).toMatch(/dogovorOf\(|dogovorPartnera\(/);
    expect(t).toContain("NO_CONTRACT");
    expect(t).not.toMatch(/if \(!own\[0\]\.contract_no\)|contract_no\s*\?\s*\S+\s*:\s*null.*no_contract/);
  });
  it("osnovanieDogovora объявлена только в lib/partner/dogovor.ts", () => {
    expect(src("lib/partner/dogovor.ts")).toContain("export function osnovanieDogovora");
    expect(src("lib/lk/limit.ts")).not.toContain("export function osnovanieDogovora");
  });
});
