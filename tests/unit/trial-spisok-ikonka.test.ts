// Z1930 (№5 шаг 1): у ковра и шкафа без фото плитка списка «Предметы интерьера» в туре рисует значок роли, а не пустую серую плашку.
// Одна общая логика для всех предметов без фото: тот же рисунок вида сверху, что и на плане (`trIconShapes`).
import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (n: string) => {
  const a = html.indexOf(`// ${n} START`), b = html.indexOf(`// ${n} END`);
  if (a < 0 || b < a) throw new Error(`в странице нет блока ${n}`);
  return html.slice(a, b);
};
const api = new Function(
  `${["TIPRU", "TRICON", "TRTHICO"].map(cut).join("\n")}\nreturn {trThIconType, trThIconSvg, trThIconTip, trThNeedsIcon};`,
)() as {
  trThIconType: (r: string) => string;
  trThIconSvg: (r: string) => string;
  trThIconTip: (en: boolean) => string;
  trThNeedsIcon: (key: string, ix: number) => boolean;
};
const shapes = (svg: string) => (svg.match(/<(rect|line|circle|ellipse)\b/g) ?? []).length;
const fills = (svg: string) => [...svg.matchAll(/fill="([^"]+)"/g)].map((m) => m[1]).filter((f) => f !== "none");

describe("значок вместо пустой плитки в списке тура (Z1930)", () => {
  it("роль → вид значка: русская, английская от нейросети, с номером места, ёфикация ковра", () => {
    expect(api.trThIconType("ковёр")).toBe("ковёр");
    expect(api.trThIconType("ковер")).toBe("ковёр");
    expect(api.trThIconType("rug")).toBe("ковёр");
    expect(api.trThIconType("шкаф 2")).toBe("шкаф");
    expect(api.trThIconType("wardrobe")).toBe("шкаф");
    expect(api.trThIconType("")).toBe("");
  });

  it("ковёр и шкаф получают значок — это не пустая плитка; шкаф рисуется иначе, чем ковёр", () => {
    const rug = api.trThIconSvg("ковёр"), wardrobe = api.trThIconSvg("шкаф");
    expect(rug.startsWith("<svg ")).toBe(true);
    expect(shapes(rug)).toBeGreaterThanOrEqual(1);
    expect(shapes(wardrobe)).toBeGreaterThan(shapes(rug)); // корпус + створки
    expect(rug).not.toBe(wardrobe);
    expect(fills(rug).length).toBeGreaterThan(0);          // заливка в тон, не «none»
  });

  it("любой другой вид и пустая роль — тоже значок (скруглённый прямоугольник в тон), а не пустота; тонкая линия не масштабируется", () => {
    for (const r of ["пуф", "something-new", "", "диван", "кровать", "стол обеденный"]) {
      const s = api.trThIconSvg(r);
      expect(shapes(s), r).toBeGreaterThanOrEqual(1);
      expect(s, r).toContain('vector-effect="non-scaling-stroke"');
      expect(s, r).toContain('aria-hidden="true"');
    }
  });

  it("правило: значок сразу — нет ключа модели или предмета нет в расстановке; иначе ждём снимок сцены", () => {
    expect(api.trThNeedsIcon("", 3)).toBe(true);        // ковёр: модели нет
    expect(api.trThNeedsIcon("m1|100|50|80", -1)).toBe(true); // декор вне расстановки
    expect(api.trThNeedsIcon("m1|100|50|80", 4)).toBe(false); // шкаф с моделью: сперва снимок
  });

  it("подпись плитки — RU и EN", () => {
    expect(api.trThIconTip(false)).toBe("Фото пока нет");
    expect(api.trThIconTip(true)).toBe("No photo yet");
  });

  it("страница: оба вызова trThPic передают роль строки; после 3 опросов без снимка плитки получают значок; снимок позже заменяет значок", () => {
    expect(html.split("trThPic(own,a.role)").length - 1).toBe(2);
    expect(html).toContain("if(_trThN>=3)document.querySelectorAll('#shot .pinlist .tr-thph[data-th]:not(.tr-thico)').forEach(e=>trThIconFill(e,e.dataset.role))");
    expect(html).toContain("e.replaceWith(im)");
    expect(html).toContain(".tr-thico svg{width:48px;height:48px");
  });
});
