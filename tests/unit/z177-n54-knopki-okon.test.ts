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

describe("n54в: все окна с рядом кнопок — список из файлов, не вручную", () => {
  const lkFiles = readdirSync(LK).filter((f) => f.endsWith(".tsx"));
  const read = (f: string) => readFileSync(path.join(LK, f), "utf8");
  it("нигде в components/lk нет старого ряда «flex-col-reverse … sm:flex-row» вне липкой панели", () => {
    const bad: string[] = [];
    for (const f of lkFiles) read(f).split("\n").forEach((l, i) => { if (/flex-col-reverse[^"]*sm:flex-row/.test(l) && !l.includes("sticky bottom-0")) bad.push(`${f}:${i + 1}`); });
    expect(bad).toEqual([]);
  });
  it("липкая панель: кнопок больше одной — они в общем ряду DLG_ACTIONS (в самой панели — не больше одной своей)", () => {
    const bad: string[] = [];
    for (const f of lkFiles) {
      const lines = read(f).split("\n");
      lines.forEach((l, i) => {
        if (!l.includes("sticky bottom-0") || !/flex-col-reverse/.test(l)) return;
        const indent = l.match(/^\s*/)![0];
        let j = i + 1;
        while (j < lines.length && !(lines[j]!.startsWith(indent + "</div>") && lines[j]!.trim() === "</div>")) j++;
        const panel = lines.slice(i + 1, j).join("\n");
        const buttons = (panel.match(/<Button\b/g) ?? []).length;
        if (buttons > 1 && !/className=\{[^}]*DLG_ACTIONS/.test(panel)) bad.push(`${f}:${i + 1}`);
        if (buttons > 1 && /className=\{[^}]*DLG_ACTIONS/.test(panel)) {
          const outside = panel.replace(/<div className=\{[^}]*DLG_ACTIONS[^}]*\}>[\s\S]*?\n\s*<\/div>/, "");
          if ((outside.match(/<Button\b/g) ?? []).length > 1) bad.push(`${f}:${i + 1} (вне ряда >1 кнопки)`);
        }
      });
    }
    expect(bad).toEqual([]);
  });
  it("окно «Пределы» — пара «Закрыть / Сохранить» в DLG_ACTIONS", () => {
    expect(read("PredelyDialog.tsx")).toMatch(/<div className=\{DLG_ACTIONS\}>\s*<Button[^>]*onPress=\{onClose\}/);
  });
});
