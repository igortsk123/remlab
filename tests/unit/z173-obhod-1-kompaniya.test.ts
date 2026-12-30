// Z173 обход кабинета (d1-obhod-1, «Компания»): код партнёра — в том виде, в каком его ищет сверка оплаты; роль бухгалтера — по таблице прав.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { parsePurpose, rlCode } from "@/lib/subscription/naznachenie";
import { can } from "@/lib/access/roles";

const src = readFileSync("components/lk/CompanyView.tsx", "utf8");

describe("Z173 Компания: код партнёра как в платёжке", () => {
  it("на экране — rlCode(код), тот же источник, что «Подписка» и письма", () => {
    expect(src).toMatch(/<Fact k="Код партнёра" v=\{rlCode\(data\.code\)\}/);
    expect(src).not.toMatch(/<Fact k="Код партнёра" v=\{data\.code\}/);
  });
  it("показанный код сверка оплаты находит в назначении платежа", () => {
    const shown = rlCode("sborka1");
    expect(shown).toBe("RL-sborka1");
    expect(parsePurpose(`Оплата по счёту № 15, код партнёра ${shown}`).code).toBe("sborka1");
  });
});

describe("Z173 Компания: подпись роли бухгалтера совпадает с правами", () => {
  const buh = { role: "accountant" as const, staffId: 1, canTry: false, canApi: false };
  it("деньги видит, ключей и сотрудников — нет (lib/access/roles.ts)", () => {
    expect(can(buh, "finance.view")).toBe(true);
    expect(can(buh, "plans.view.all")).toBe(true);
    expect(can(buh, "keys.company")).toBe(false);
    expect(can(buh, "staff.manage")).toBe(false);
    expect(can(buh, "plans.create.lk")).toBe(false);
  });
  it("текст на экране говорит то же самое", () => {
    expect(src).toContain("Бухгалтер</b> — деньги: лимит, история, отчёт, счета и подписка; задания только смотрит, ключей и сотрудников не видит.");
    expect(src).not.toContain("только счета и историю");
  });
});
