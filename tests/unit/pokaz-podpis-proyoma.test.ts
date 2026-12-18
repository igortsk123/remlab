import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z39 (владелец TG 6387/6389/6390): в правке плана «как на этажах» ширина проёма — числом («99 см») прямо у проёма, пока его тянут;
// слов «Дверь»/«Окно» и «до угла …» нет, нижняя строка пуста. Код — прямо из `flat215-demo/index.html`.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");

function fn(name: string): string {
  const a = html.indexOf(`function ${name}(`);
  if (a < 0) throw new Error(`в странице нет функции ${name}`);
  let d = 0;
  const i = html.indexOf("{", a);
  for (let j = i; j < html.length; j++) { if (html[j] === "{") d++; else if (html[j] === "}" && --d === 0) return html.slice(a, j + 1); }
  throw new Error(`не закрыта функция ${name}`);
}

describe("подпись ширины проёма у проёма (Z39)", () => {
  const width = (en: boolean, w: number) => new Function("TR_EN", `${fn("troWidthTxt")}; return troWidthTxt;`)(() => en)({ w });
  it("только число и единица: «99 см» / «99 cm», без слов «Дверь», «Окно», «до угла»", () => {
    expect(width(false, 99)).toBe("99 см"); expect(width(true, 99)).toBe("99 cm");
    expect(width(false, 98.6)).toBe("99 см");                                             // реальная ширина, округлённая до сантиметра
    expect(width(false, 47.2)).not.toMatch(/Дверь|Окно|угла/);
  });
  it("на плане: пока тянут (TRO.drag) — ширина, в покое — пусто; вне «как на этажах» — прежняя полная подпись", () => {
    const o = fn("troOverlay");
    expect(o).toContain("tx.textContent=trKakEtazhi()?(TRO.drag?troWidthTxt(op):''):troInfo(op);");
    expect(o).toContain("'data-tr-op-lbl':'1'");                                           // у проёма: тот же узел подписи, рядом с ручками
  });
  it("нижняя строка «как на этажах» пуста, пока проём выбран (ошибка-предел — по-прежнему в строке)", () => {
    const p = fn("troPaint");
    expect(p).toContain("trKakEtazhi()?'':troInfo(op)");
    expect(p).not.toContain("trKakEtazhi()&&!TRO.drag?'':troInfo(op)");                   // прежнее «в полосе внизу, пока тянут» убрано
    expect(p).toContain("TRO.drag&&TRO.err&&TRE_TXT[TRO.err]");                            // отказ «Дверь бывает от 45 до 160 см…» остаётся
    expect(fn("troBarKak")).toContain(":op?`<b data-tr-op-info></b>`:TRO.add");           // полоса снизу у выбранного проёма — без текста (перед ним теперь ветка выбранной комнаты, z64)
  });
});
