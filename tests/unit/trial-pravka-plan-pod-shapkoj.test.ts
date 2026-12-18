import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Владелец TG 7955: после «✎ Исправить» прокрутка оставалась прежней, верх плана уходил под липкую шапку «Ваша планировка».
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const fn = (name: string): string => {
  const a = html.indexOf(`function ${name}(`);
  let d = 0;
  for (let i = html.indexOf("{", a); i < html.length; i++) {
    if (html[i] === "{") d++;
    if (html[i] === "}" && --d === 0) return html.slice(a, i + 1);
  }
  return "";
};

describe("вход в правку: план виден целиком под шапкой", () => {
  it("troEnter подводит план под шапку сразу и после перерисовки", () => {
    const enter = html.split("\n").find((l) => l.startsWith("function troEnter(")) ?? "";
    expect(enter).toContain("trRedraw(); troPlanVisible(); requestAnimationFrame(troPlanVisible)");
  });

  const run = (wrapTop: number, hd: number | null, mix: number | null) => {
    const el = (bottom: number) => ({ hidden: false, offsetParent: {}, getBoundingClientRect: () => ({ bottom }) });
    const ids: Record<string, unknown> = { hmHd: hd === null ? null : el(hd), hmCert: null, hmMix: mix === null ? null : el(mix) };
    const calls: number[] = [];
    const doc = {
      querySelector: () => ({ getBoundingClientRect: () => ({ top: wrapTop }) }),
      getElementById: (id: string) => ids[id] ?? null,
    };
    new Function("document", "scrollBy", `${fn("troPlanVisible")}; troPlanVisible();`)(doc, (o: { top: number }) => calls.push(o.top));
    return calls;
  };

  it("план под шапкой (ПК: верх −131, шапка до 68) — страница едет вверх на высоту скрытого + 8", () => {
    expect(run(-131, 68, null)).toEqual([-207]);
  });
  it("с липкой строкой стиля ниже шапки — учитывается и она", () => {
    expect(run(60, 68, 108)).toEqual([-56]);
  });
  it("план уже ниже шапки — страницу не двигаем", () => {
    expect(run(180, 60, null)).toEqual([]);
    expect(run(76, 68, null)).toEqual([]);
  });
});
