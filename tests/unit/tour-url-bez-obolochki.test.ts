import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
// @ts-expect-error — .mjs без типов
import { bezObolochki } from "@/tools/ops/lib/tour-url.mjs";

// Оболочка тура (14.12) спрятала страницу тура в рамку: замер `card-timeline.mjs` видел «none», пока адрес не вёл на `?staryj=1`.
const T = "Bnnl4DNMuVGm7CEmb32fxA";

describe("bezObolochki", () => {
  it("адрес тура получает staryj=1, остальные параметры целы", () => {
    const u = new URL(bezObolochki(`https://remont-lab.online/try/${T}/tour?live=force&k=abc`));
    expect(u.searchParams.get("staryj")).toBe("1");
    expect(u.searchParams.get("live")).toBe("force");
    expect(u.searchParams.get("k")).toBe("abc");
  });
  it("слэш в конце и уже стоящий staryj — без дублей", () => {
    expect(bezObolochki(`https://x.y/try/${T}/tour/?staryj=1`)).toBe(`https://x.y/try/${T}/tour/?staryj=1`);
  });
  it("не тур (витрина /demo, страница задания) — без изменений", () => {
    expect(bezObolochki("https://x.y/demo?live=force")).toBe("https://x.y/demo?live=force");
    expect(bezObolochki(`https://x.y/try/${T}`)).toBe(`https://x.y/try/${T}`);
  });
  it("card-timeline.mjs открывает страницу через bezObolochki", () => {
    expect(readFileSync("tools/ops/card-timeline.mjs", "utf8")).toMatch(/page\.goto\(bezObolochki\(URL0\)|p\.goto\(bezObolochki\(URL0\)/);
  });
});
