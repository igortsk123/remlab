import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z177-n83м (приёмка 375×667): кнопка «Все» в переключателе-фильтре была 42×44 — цель на телефоне не меньше 44 px и по ширине.
describe("FilterGroup: цели на телефоне ≥44 px", () => {
  const src = readFileSync("components/lk/FilterGroup.tsx", "utf8");
  it("у кнопки на телефоне min-h-11 и min-w-11, с md — снято", () => {
    expect(src).toMatch(/min-h-11 min-w-11 /);
    expect(src).toMatch(/md:min-h-0 md:min-w-0 /);
  });
  // Z177-n83п: min-w-11 перебил min-width:auto — при flex-1 подпись «Ждут оплаты · 1» вылезала за кнопку (375, Счета). Кнопка не сжимается ниже подписи.
  it("кнопка не сжимается меньше своей подписи (shrink-0, ширина по содержимому), а не flex-1", () => {
    expect(src).toMatch(/min-w-11 shrink-0 grow basis-auto /);
    expect(src).not.toMatch(/min-w-11 flex-1/);
  });
});
