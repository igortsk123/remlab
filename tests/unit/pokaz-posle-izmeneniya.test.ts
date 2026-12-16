import { describe, expect, it } from "vitest";

import { chitat } from "../../tools/etazhi-stranica/inject-pokaz";

// ПОСЛЕ ИЗМЕНЕНИЯ (владелец TG 6071/6090, T-20261216-pokaz-zam, раздел Д1): замена товара, цвет, пол и стены → на телефоне шторка вниз,
// открыт «Интерьер», подпись «что выбрано · цена» — как на /demo (`devSet`, `swatchShow`, `vwAfterChange`). ПК не трогаем.
const c = chitat();

function stand(tel: boolean, tab: string) {
  const a = c.skript.indexOf("let tostT = 0;"), b = c.skript.indexOf("\n}\n", c.skript.indexOf("function posleIzmeneniya(")) + 3;
  if (a < 0 || b < a) throw new Error("в оболочке нет posleIzmeneniya");
  const S = { tab, shot: 3, snova: false }, log: string[] = [];
  const Sh = { tel: () => tel, set: (p: number) => log.push("shtorka " + p) };
  const f = new Function("S", "Sh", "draw", "$", "el", "document", "L", "money", `${c.skript.slice(a, b)}\nreturn posleIzmeneniya;`)(
    S, Sh, () => log.push("draw"), () => null, () => ({}), { getElementById: () => null, querySelector: () => ({ append() {} }) }, (x: { name: string }) => x.name, (v: number) => v + " ₽",
  ) as (p?: string) => void;
  return { S, log, f };
}

describe("после замены / цвета / пола", () => {
  it("телефон: из «Фото» и «Планировки» открывается «Интерьер», шторка вниз; из «3D вид» остаёмся", () => {
    for (const [tab, kuda] of [["foto", "interyer"], ["plan", "interyer"], ["tur", "tur"], ["interyer", "interyer"]] as const) {
      const s = stand(true, tab); s.f();
      expect(s.S.tab, tab).toBe(kuda);
      expect(s.log, tab).toContain("shtorka 0");
    }
  });

  it("ПК: ничего не двигается", () => {
    const s = stand(false, "foto"); s.f("x");
    expect(s.S.tab).toBe("foto");
    expect(s.log).toEqual([]);
  });

  it("вызвана на всех путях: замена панелью у предмета (prinyat), цвет (recolor), пол и стены (finishes)", () => {
    expect(c.skript).toMatch(/draw\(\); posleIzmeneniya\(podpisTovara\(x\)\);\n\}/);                 // prinyat
    expect(c.skript).toMatch(/zamenit3d\(x\); draw\(\); posleIzmeneniya\(podpisTovara\(x\)\);/);      // recolor
    expect(c.skript).toContain("vStsenu({type: 'otdelka', gid: g.id, vid: v.id}); menyal(room().id); draw(); posleIzmeneniya(v.name);");   // finishes
    expect(c.skript).toMatch(/function kZamene\(\) \{[\s\S]*?Sh\.set\(0\)/);                           // замена из окна подбора — как было
    expect(c.css).toContain(".tost.on{opacity:1");
  });
});
