import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { STATUS_LABEL } from "@/lib/admin/partners-view";

// Правки d1 по кабинету партнёра (кадры 25.12): слова и разметка экранов проверяем по исходникам — экраны клиентские.
const src = (p: string) => readFileSync(p, "utf8");

describe("кабинет партнёра: правки d1", () => {
  it("конец пакета — одним словом «Пакет закончился» в кабинете и в «Админе»", () => {
    const all = src("components/lk/LimitView.tsx") + src("components/lk/PlansView.tsx");
    expect(all).not.toMatch(/Лимит истёк|Пакет кончился|Когда пакет заканчивается/);
    expect(all.match(/Пакет закончился/g)!.length).toBeGreaterThanOrEqual(3);
    expect(STATUS_LABEL.exhausted).toBe("Пакет закончился");
  });
  it("«Лимит»: нет «% израсходовано», «порог 15 %» и подсказки про цвет; письмо — одной строкой", () => {
    const t = src("components/lk/LimitView.tsx");
    expect(t).not.toMatch(/израсходовано|порог 15|Цвет полосы выше/);
    expect(t).toContain("Письмо придёт, когда при вашем темпе остатка хватит менее чем на 14 дней");
    expect(t).toContain("осталось из");
    expect(t).toContain("потрачено");
  });
  it("«Лимит»: полоса берёт остаток, не потраченное", () => {
    const t = src("components/lk/LimitView.tsx");
    expect(t).toContain("limitNumbers(remaining, size).barPercent");
    expect(t).not.toContain("usedPercent");
  });
  it("«Лимит»: столбики с числом над ними; пустой день — без цветной черты", () => {
    const t = src("components/lk/LimitView.tsx");
    expect(t).toContain("x.n > 0 && <span");
    expect(t).toContain('x.n > 0 ? "bg-brand-solid" : "bg-quaternary"');
  });
  it("«Задания»: срок тура одной строкой («дата · осталось …»), без второй строки", () => {
    const t = src("components/lk/PlansView.tsx");
    const tour = t.slice(t.indexOf("function Tour"), t.indexOf("function Banner"));
    expect(tour).toContain("whitespace-nowrap");
    expect(tour).toContain("· {left}");   // ПК — одна строка с точкой; телефон — отдельная ветка wrap (тест круга 3)
    expect(tour).toContain("· {left}");
  });
  it("«Ключи»: описание — один раз (в карточках), подзаголовка страницы нет", () => {
    const t = src("components/lk/KeysView.tsx");
    expect(t).not.toContain("Ключ нужен вашему сайту");
    expect(t.match(/Ключ нужен сайту, чтобы отправлять планировки/g)!.length).toBe(1);
  });
  it("знак RemLab — плитка «R», не пустой кружок", () => {
    expect(src("components/lk/BrandMark.tsx")).toMatch(/rounded-md bg-brand-solid[\s\S]*>\s*R\s*<\/span>/);
    expect(src("components/lk/Shell.tsx")).toContain("<BrandMark />");
    expect(src("components/lk/Shell.tsx")).not.toContain("rounded-full bg-brand-solid");
  });
});
