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

  // Д2: пол выбрали — камера смотрит на пол (из текущей точки, плавно вниз); стены, «Фото»/«3D вид» и повтор выбора после загрузки сцены — взгляд не трогают
  function stendPol(opts: { kind?: string; vid?: string; pitch?: number; mode?: string }) {
    const a = c.vid.indexOf("  var PITCH_POL"), b = c.vid.indexOf("\n  }\n", c.vid.indexOf("function vzglyadNaPol")) + 5;
    if (a < 0 || b < a) throw new Error("в слое нет vzglyadNaPol");
    const dy: number[] = [], VW = { mode: opts.mode ?? "walk", free: false };
    const sc = { pose: () => ({ pitch: opts.pitch ?? -10 }), look: (_x: number, y: number) => dy.push(y) };
    const LIVE = { scene: sc };
    const f = new Function("devGroups", "want", "LIVE", "VW", "vwCamsUi", "setTimeout", `${c.vid.slice(a, b)}\nreturn vzglyadNaPol;`)(
      () => [{ id: "pol", kind: opts.kind ?? "flooring" }], { vid: opts.vid ?? "interyer" }, LIVE, VW, () => {}, (fn: () => void) => fn(),
    ) as (gid: string) => void;
    f("pol");
    return { dy, VW };
  }

  it("пол: взгляд опускается до предела наклона, плавно; уже ниже — не трогаем", () => {
    const s = stendPol({ pitch: -10 });
    expect(s.dy.length).toBe(12);
    expect(s.dy.reduce((t, v) => t + v, 0) * 0.18).toBeCloseTo(-10 - -52, 5);   // look(0, dy): наклон −= dy × 0,18
    expect(s.VW.free).toBe(true);
    expect(stendPol({ pitch: -60 }).dy).toEqual([]);
  });

  it("стены, другая вкладка, не «ходьба» — взгляд не меняется; флаг fokus — только у нажатия человека", () => {
    expect(stendPol({ kind: "walls" }).dy).toEqual([]);
    expect(stendPol({ vid: "tur" }).dy).toEqual([]);
    expect(stendPol({ vid: "plan" }).dy).toEqual([]);
    expect(stendPol({ mode: "photo" }).dy).toEqual([]);
    expect(c.skript).toContain("vStsenu({type: 'otdelka', gid: g.id, vid: v.id, fokus: true})");
    expect(c.skript).toContain("vStsenu({type: 'otdelka', gid, vid})");                      // повтор после загрузки сцены — без флага
    expect(c.vid).toContain("if (d.fokus) vzglyadNaPol(d.gid);");
  });

  it("вызвана на всех путях: замена панелью у предмета (prinyat), цвет (recolor), пол и стены (finishes)", () => {
    expect(c.skript).toMatch(/draw\(\); posleIzmeneniya\(podpisTovara\(x\)\);\n\}/);                 // prinyat
    expect(c.skript).toMatch(/zamenit3d\(x\); draw\(\); posleIzmeneniya\(podpisTovara\(x\)\);/);      // recolor
    expect(c.skript).toContain("vStsenu({type: 'otdelka', gid: g.id, vid: v.id, fokus: true}); menyal(room().id); draw(); posleIzmeneniya(v.name);");   // finishes
    expect(c.skript).toMatch(/function kZamene\(\) \{[\s\S]*?Sh\.set\(0\)/);                           // замена из окна подбора — как было
    expect(c.css).toContain(".tost.on{opacity:1");
  });
});
