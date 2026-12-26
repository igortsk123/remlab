// Z144 (владелец TG 6333): ВСЕ элементы ЛК и админки — только из компонентов дизайн-системы (components/base, components/application):
// никаких самодельных <button>, <input>, <select>, <table>, <textarea>, <a role="button"> в components/lk и страницах /admin, /lk.
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const files = execFileSync("git", ["ls-files", "components/lk", "app/admin", "app/lk"], { encoding: "utf8" })
  .split("\n")
  .filter((f) => /\.tsx$/.test(f));
const BARE = /<(button|input|select|table|textarea)[\s>/]|role="button"/;

describe("ЛК и админка: свои кнопки и поля запрещены", () => {
  it("список файлов не пуст (страж видит код)", () => {
    expect(files.length).toBeGreaterThan(30);
    expect(files).toContain("components/lk/UploadsView.tsx");
    expect(files).toContain("components/lk/Shell.tsx");
  });

  it("нигде нет голых button/input/select/table/textarea", () => {
    const bad = files.filter((f) => BARE.test(readFileSync(f, "utf8")));
    expect(bad).toEqual([]);
  });

  it("переключатели-фильтры — одна общая группа кнопок (FilterGroup)", () => {
    for (const f of ["components/lk/LedgerTable.tsx", "components/lk/SchetaView.tsx", "components/lk/PlansView.tsx"]) expect(readFileSync(f, "utf8"), f).toContain("<FilterGroup");
    expect(readFileSync("components/lk/FilterGroup.tsx", "utf8")).toContain("<ButtonGroup");
  });

  it("«Закрыть» в окнах — CloseButton дизайн-системы", () => {
    for (const f of ["components/lk/AccessDialog.tsx", "components/lk/KeyDialogs.tsx", "components/lk/PackageDialog.tsx", "components/lk/TopupDialog.tsx", "components/lk/PlanDialogs.tsx", "components/lk/PlanUploadDialogs.tsx", "components/lk/NachisleniyaDialogs.tsx"])
      expect(readFileSync(f, "utf8"), f).toContain("<CloseButton");
  });
});
