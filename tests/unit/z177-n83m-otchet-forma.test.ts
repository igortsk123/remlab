import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z177-n83м (приёмка 768): форма периода «Отчёт для акта» выходила за карточку (кнопка «Показать» справа, скролл вбок 807>768) — ряд должен переноситься.
describe("OtchetView: форма периода не рвёт ширину", () => {
  it("ряд «С · По · Показать» переносится на узкой ширине", () => {
    const src = readFileSync("components/lk/OtchetView.tsx", "utf8");
    expect(src).toMatch(/sm:flex-row sm:flex-wrap sm:items-end/);
  });
});
