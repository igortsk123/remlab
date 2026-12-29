import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { ACT_LINK } from "@/components/lk/table-actions";

// Z177-n54 п.1–5 (находки a6, n52): защита от возврата двух мелочей. Тесты по тексту файлов — в проекте нет рендера компонентов в юнитах.
const src = (p: string) => readFileSync(path.join(process.cwd(), p), "utf8");

describe("/partner/report: ответ 403 дочитываем", () => {
  const code = src("components/partner/ReportPage.tsx");
  it("перед setState(denied) читается тело ответа (иначе chromium держит запрос «незавершённым»)", () => {
    const i403 = code.indexOf("res.status === 403");
    const iText = code.indexOf("await res.text()", i403);
    const iDenied = code.indexOf('setState("denied")', i403);
    expect(i403).toBeGreaterThan(-1);
    expect(iText).toBeGreaterThan(i403);
    expect(iDenied).toBeGreaterThan(iText);
  });
});

describe("ЛК → Задания: «Изменить / Продлить / Снять» — одной ширины", () => {
  it("общий класс ACT_LINK задаёт минимальную ширину и центровку", () => {
    expect(ACT_LINK).toContain("min-w-");
    expect(ACT_LINK).toContain("justify-center");
  });
  it("все три ссылки в таблице заданий используют ACT_LINK", () => {
    const code = src("components/lk/PlansView.tsx");
    for (const fn of ["setRename(p)", "setExtend(p)", "setRevoke(p)"]) {
      const m = new RegExp(`color="link-color"[^>]*onPress=\\{\\(\\) => ${fn.replace(/[()]/g, "\\$&")}\\}`).exec(code);
      expect(m?.[0], fn).toContain("ACT_LINK");
    }
  });
});

describe("«Админ»: надпись в шапке и меню", () => {
  it("в области admin написано «RemLab Админ», а не «RemLab ЛК» (находка a6 К-10)", () => {
    const code = src("components/lk/Shell.tsx");
    expect(code).toContain(`area === "admin" ? "RemLab Админ" : "RemLab ЛК"`);
    expect(code.match(/<Brand area=\{area\} \/>/g)?.length).toBe(3);
  });
});
