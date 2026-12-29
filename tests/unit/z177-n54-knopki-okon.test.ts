import { readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { DLG_ACTIONS } from "@/components/lk/dialog-actions";

// Z177-n54: кнопки внизу окон («Отмена» + основная) — одной ширины. Ряд только через `DLG_ACTIONS`, не `sm:flex-row sm:justify-end`
// (там кнопки по своему тексту: 90 и 143 px рядом — находка a6 К-3).

const LK = path.join(process.cwd(), "components/lk");
const files = readdirSync(LK).filter((f) => f.endsWith(".tsx"));

describe("ряд кнопок окна — одной ширины", () => {
  it("класс ряда: колонки поровну по самой длинной подписи, вправо; на телефоне друг под другом", () => {
    expect(DLG_ACTIONS).toContain("sm:grid");
    expect(DLG_ACTIONS).toContain("sm:auto-cols-fr");
    expect(DLG_ACTIONS).toContain("sm:grid-flow-col");
    expect(DLG_ACTIONS).toContain("sm:w-fit");
    expect(DLG_ACTIONS).toContain("sm:ml-auto");
    expect(DLG_ACTIONS).toContain("flex-col-reverse");
  });

  it("в окнах кабинета нет ряда «Отмена + кнопка» по тексту (flex-row justify-end)", () => {
    const bad = files.filter((f) => {
      const src = readFileSync(path.join(LK, f), "utf8");
      return /className="flex flex-col-reverse gap-3 sm:flex-row sm:justify-end"/.test(src);
    });
    expect(bad).toEqual([]);
  });

  it("каждое окно, где используется DLG_ACTIONS, его подключает", () => {
    for (const f of files) {
      const src = readFileSync(path.join(LK, f), "utf8");
      if (src.includes("{DLG_ACTIONS}")) expect(src, f).toContain('from "@/components/lk/dialog-actions"');
    }
  });
});
