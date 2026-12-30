// Z173 обход кабинета (d1-obhod-2, «Подписка»): отключённая кнопка говорит, чего не хватает; подсказки без служебных слов; форма на ПК не во всю ширину.
import { describe, expect, it } from "vitest";
import { readFileSync } from "node:fs";
import { chegoNeHvataet } from "@/lib/subscription/view";

const src = readFileSync("components/lk/PodpiskaView.tsx", "utf8");
const vse = { qtyOk: true, dayOk: true, firstOk: true };

describe("Z173 Подписка: чего не хватает, чтобы оформить", () => {
  it("всё заполнено — подсказки нет, кнопка нажимается", () => {
    expect(chegoNeHvataet({ ...vse, mode: "new" })).toBeNull();
    expect(chegoNeHvataet({ ...vse, firstOk: false, mode: "edit" })).toBeNull();   // в правке месяца первого счёта нет
  });
  it("пустая форма — перечислены все три поля", () => {
    expect(chegoNeHvataet({ qtyOk: false, dayOk: false, firstOk: false, mode: "new" }))
      .toBe("Чтобы оформить, заполните: сколько планировок в месяц, число месяца для счёта, месяц первого счёта.");
  });
  it("в правке — «сохранить» и только недостающее", () => {
    expect(chegoNeHvataet({ ...vse, qtyOk: false, mode: "edit" })).toBe("Чтобы сохранить, заполните: сколько планировок в месяц.");
  });
  it("кнопка отключается ровно тогда, когда есть подсказка, и подсказка показана", () => {
    expect(src).toContain("isDisabled={nehvataet !== null}");
    expect(src).toContain('data-testid="chego-ne-hvataet">{nehvataet}</p>');
    expect(src).toMatch(/chegoNeHvataet\(\{ qtyOk: qty !== null, dayOk, firstOk: !!first, mode \}\)/);
  });
});

describe("Z173 Подписка: слова и вид", () => {
  it("без «ступени» в подсказке объёма", () => {
    expect(src).toContain('hint="Чем больше планировок в месяц, тем дешевле каждая"');
    expect(src).not.toContain("по ступени этого объёма");
  });
  it("письма: «потом — менее чем на 3 дня», подсказка флажка размером остальных (text-sm)", () => {
    expect(src).toMatch(/hint=\{<span className="text-sm">Письмо, когда .* дней, потом — менее чем на \{SUB_TERMS\.criticalDays\} дня,/);
  });
  it("форма на ПК ограничена по ширине", () => {
    expect(src).toContain('<form noValidate className="flex flex-col gap-4 md:max-w-2xl"');
  });
});
