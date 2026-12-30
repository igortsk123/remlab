import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z177-n83м (приёмка 375×667): кнопка «Все» в переключателе-фильтре была 42×44 — цель на телефоне не меньше 44 px и по ширине.
describe("FilterGroup: цели на телефоне ≥44 px", () => {
  const src = readFileSync("components/lk/FilterGroup.tsx", "utf8");
  it("у кнопки на телефоне min-h-11 и min-w-11, с md — снято", () => {
    expect(src).toMatch(/min-h-11 min-w-11 /);
    expect(src).toMatch(/md:min-h-0 md:min-w-0 /);
  });
});
