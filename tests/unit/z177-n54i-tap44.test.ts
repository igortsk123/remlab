import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";

// Z177-n54и (c5 itog, колонка 375): на телефоне цель нажатия — не меньше 44 px. В экранных файлах «Счета», «Подписки», «Все загрузки», «Журнал», «Партнёры»
// кнопка размера md/sm и поле ввода получают `min-h-11 md:min-h-0` (на ПК — прежняя высота). Табличные кнопки (ACT_BTN/ACT_ICON — таблица только на ПК) и скрытые на телефоне — вне правила.

const LK = path.join(process.cwd(), "components/lk");
const FILES = ["SchetaView.tsx", "PodpiskiAdmin.tsx", "UploadsView.tsx", "JournalView.tsx", "PartnersView.tsx"];
const TAP = /min-h-11/;

/** Открывающие теги <Button …> / <Input …> одной строкой (до первой `>` вне фигурных скобок). */
function tags(src: string, name: string): { line: number; tag: string }[] {
  const out: { line: number; tag: string }[] = [];
  const lines = src.split("\n");
  lines.forEach((text, i) => {
    let from = 0;
    for (;;) {
      const at = text.indexOf(`<${name} `, from);
      if (at < 0) break;
      let depth = 0;
      let end = text.length;
      for (let k = at; k < text.length; k++) {
        const ch = text[k];
        if (ch === "{") depth++;
        else if (ch === "}") depth--;
        else if (ch === ">" && depth === 0 && text[k - 1] !== "=") { end = k; break; }
      }
      out.push({ line: i + 1, tag: text.slice(at, end) });
      from = end;
    }
  });
  return out;
}

describe("Z177-n54и: цели нажатия ≥ 44 px на 375 в экранных файлах", () => {
  for (const f of FILES) {
    const src = readFileSync(path.join(LK, f), "utf8");
    it(`${f}: кнопки и поля ввода — min-h-11`, () => {
      const bad: string[] = [];
      for (const { line, tag } of tags(src, "Button")) {
        if (/ACT_ICON|ACT_BTN|ACT_LINK|hidden md:/.test(tag)) continue;       // таблица только на ПК / скрыто на телефоне
        if (!/size=/.test(tag)) continue;
        if (!TAP.test(tag)) bad.push(`${f}:${line} ${tag.slice(0, 80)}`);
      }
      for (const { line, tag } of tags(src, "Input")) {
        if (!TAP.test(tag)) bad.push(`${f}:${line} ${tag.slice(0, 80)}`);
      }
      expect(bad).toEqual([]);
    });
  }
  it("строка счёта на телефоне: широкие кнопки «Оплата пришла» и УПД не ниже 44", () => {
    const src = readFileSync(path.join(LK, "SchetaView.tsx"), "utf8");
    expect(src.match(/className=\{wide \? "w-full min-h-11" : ACT_BTN\}/g)).toHaveLength(2);
  });
});
