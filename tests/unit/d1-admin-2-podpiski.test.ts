// Обход Админа d1 (d1-admin-2, «Подписки» → форма по письму клиента): кнопка говорит, чего не хватает; ЭДО и дата договора — словами.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { chegoNeHvataetAdmin } from "@/lib/admin/podpiski-form";

const src = readFileSync("components/lk/PodpiskiAdmin.tsx", "utf8");
const vse = { partner: true, qtyOk: true, dayOk: true, firstOk: true };

describe("Обход Админа: Подписки — чего не хватает", () => {
  it("всё заполнено — подсказки нет", () => {
    expect(chegoNeHvataetAdmin(vse)).toBeNull();
  });
  it("пустая форма — все четыре поля по порядку формы", () => {
    expect(chegoNeHvataetAdmin({ partner: false, qtyOk: false, dayOk: false, firstOk: false }))
      .toBe("Чтобы оформить, заполните: партнёр, планировок в месяц, число месяца, месяц первого счёта.");
  });
  it("не выбран только партнёр", () => {
    expect(chegoNeHvataetAdmin({ ...vse, partner: false })).toBe("Чтобы оформить, заполните: партнёр.");
  });
  it("кнопка отключена ровно тогда, когда есть подсказка, и подсказка видна", () => {
    expect(src).toContain("isDisabled={nehvataet !== null}>Оформить и отправить подтверждение");
    expect(src).toContain('data-testid="chego-ne-hvataet-admin">{nehvataet}</p>');
    expect(src).toContain("chegoNeHvataetAdmin({ partner: !!f.partnerId, qtyOk: qty !== null, dayOk: !!day, firstOk: !!first })");
  });
});

describe("Обход Админа: Подписки — слова", () => {
  it("ЭДО — «номер участника у оператора», без «идентификатора»", () => {
    expect(src).toContain('label="ЭДО: номер участника у оператора"');
    expect(src).not.toContain("ЭДО: идентификатор");
  });
  it("дата договора: формат в подсказке, не в названии", () => {
    expect(src).toContain('label="Договор от" value={f.contractDate}');
    expect(src).toContain('hint="Год-месяц-день, например 2026-12-30"');
    expect(src).not.toContain("(ГГГГ-ММ-ДД)");
  });
});
