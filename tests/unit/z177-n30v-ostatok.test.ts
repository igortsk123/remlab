// Z177 (n30в d1): группа фильтров на 768 не шире колонки; строка выбора файла в окне загрузки переносится; отказ /try/<id>/open — страница с viewport.
import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

const src = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");

describe("n30в", () => {
  it("FilterGroup: от 768 не шире колонки (w-fit + max-w-full + прокрутка), не w-auto", () => {
    const f = src("components/lk/FilterGroup.tsx");
    expect(f).toContain("w-full max-w-full overflow-x-auto md:w-fit");
    expect(f).not.toContain("md:w-auto");
    expect(f).not.toContain("md:overflow-visible");
  });
  it("окно загрузки: кнопка выбора файла и строка форматов переносятся", () => {
    const d = src("components/lk/PlanUploadDialogs.tsx");
    expect(d).toMatch(/whitespace-normal[^"]*text-center" data-testid="plan-file-trigger"/);
    expect(d).toContain('<span className="max-w-full text-sm font-normal text-tertiary">{FORMATS_TEXT}');
  });
  it("/try/<id>/open: отказ — HTML с meta viewport, не text/plain", () => {
    const o = src("app/try/[id]/open/route.ts");
    expect(o).toContain('name="viewport" content="width=device-width, initial-scale=1"');
    expect(o).toContain("return page(r.status, WHY[r.error]");
    expect(o).not.toContain("return text(r.status");
  });
});
