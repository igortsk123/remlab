import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// Z177-n54н п.5: у партнёра без начислений в «Осталось» — прочерк, а не «0 из 0» с пустой полоской (приёмка c5g, партнёр «Сборка c5»).
const LK = path.join(process.cwd(), "components/lk");
const read = (f: string) => readFileSync(path.join(LK, f), "utf8");

describe("Z177-n54н: остаток без начислений — «—»", () => {
  it("список партнёров: при credited ≤ 0 — прочерк и никакой полоски/«из»", () => {
    const src = read("PartnersView.tsx");
    const left = src.slice(src.indexOf("function Left("), src.indexOf("function RowMenu"));
    expect(left).toMatch(/if \(p\.credited <= 0\) return <span[^>]*>—<\/span>;/);
    expect(left.indexOf("p.credited <= 0")).toBeLessThan(left.indexOf("ProgressBarBase"));
  });
  it("страница партнёра: плитка «Остаток» — прочерк при credited ≤ 0, иначе «N из M»", () => {
    expect(read("NachisleniyaView.tsx")).toContain('value={s.credited > 0 ? `${num(s.remaining)} из ${num(s.credited)}` : "—"}');
  });
});
