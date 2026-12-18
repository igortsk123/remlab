import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// МАЛЕНЬКОЕ ПОМЕЩЕНИЕ — только ✎ (владелец TG 8003, ❓143): подпись «Туалет 2 м² ✎» закрывала всю маленькую комнату, нажатие попадало в неё
// и открывало окно «название и площадь» — комнату было не выбрать. Тесная комната (по месту на экране, а не по м²) оставляет один ✎.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const cut = (from: string, to: string) => {
  const i = html.indexOf(from);
  if (i < 0) throw new Error("нет в странице: " + from);
  return html.slice(i, html.indexOf(to, i));
};
const fn = (name: string) => cut(`function ${name}(`, "\n}\n") + "\n}";
const run = <T>(src: string, stubs: Record<string, unknown>): T => new Function(...Object.keys(stubs), src)(...Object.values(stubs)) as T;

describe("areaTight: тесная ли комната — по месту на экране", () => {
  // (габарит комнаты на экране, px) × (вся подпись — название и площадь, px); числа — снято на живом листе z47-001
  const tight = (bw: number, bh: number, lw: number, lh: number) =>
    run<boolean>(`${cut("const AREA_HIT=", "\n")}\n${fn("areaTight")}\nreturn areaTight(${bw},${bh},${lw},${lh});`, {});
  it("телефон, просмотр: кладовая и санузел — только ✎; прихожая, кухня, гостиная, балкон — с подписью", () => {
    expect(tight(58, 41, 66, 28)).toBe(true);      // кладовая
    expect(tight(74, 83, 56, 28)).toBe(true);      // санузел
    expect(tight(85, 113, 69, 28)).toBe(false);    // прихожая
    expect(tight(143, 116, 50, 31)).toBe(false);   // кухня
    expect(tight(142, 229, 72, 31)).toBe(false);   // гостиная
    expect(tight(165, 53, 53, 31)).toBe(false);    // балкон
  });
  it("телефон, правка (план мельче): то же — кухня 126×102 с подписью, кладовая и санузел только ✎", () => {
    expect(tight(51, 36, 66, 28)).toBe(true);
    expect(tight(65, 72, 28, 56)).toBe(true);      // санузел, подпись стоит столбцом
    expect(tight(75, 99, 69, 28)).toBe(false);     // прихожая
    expect(tight(126, 102, 50, 28)).toBe(false);   // кухня — мебель в расчёт не идёт
    expect(tight(125, 201, 72, 31)).toBe(false);   // гостиная
    expect(tight(145, 47, 53, 31)).toBe(false);    // балкон
  });
  it("ПК: санузел 133×148 и 105×117 с подписью, кладовая только ✎", () => {
    expect(tight(133, 148, 80, 38)).toBe(false);
    expect(tight(105, 117, 66, 31)).toBe(false);
    expect(tight(103, 72, 66, 28)).toBe(true);
    expect(tight(82, 57, 66, 28)).toBe(true);
    expect(tight(256, 207, 63, 38)).toBe(false);
  });
  it("правило одно для всех — зависит от места на экране, не от числа м²: та же подпись на крупном плане не тесная", () => {
    expect(tight(58, 41, 40, 14)).toBe(true);
    expect(tight(232, 164, 40, 14)).toBe(false);
  });
  it("запас под палец: подпись + поля + 44 px по ширине или по высоте", () => {
    expect(tight(100 + 20 + 43, 44, 100, 30)).toBe(true);   // чуть меньше запаса — только ✎
    expect(tight(100 + 20 + 44, 44, 100, 30)).toBe(false);
    expect(tight(44, 30 + 20 + 44, 100, 30)).toBe(false);
    expect(tight(44, 30 + 20 + 43, 100, 30)).toBe(true);
  });
});

describe("planTypo: у тесной комнаты остаётся один ✎, у обычной — подпись как была", () => {
  type Txt = { textContent: string; a: Record<string, string>; kids: { a: Record<string, string>; textContent: string }[]; setAttribute(k: string, v: unknown): void; removeAttribute(k: string): void; getAttribute(k: string): string | null; getComputedTextLength(): number; appendChild(n: unknown): void };
  const txt = (textContent: string): Txt => ({ textContent, a: {}, kids: [],
    setAttribute(k, v) { this.a[k] = String(v); }, removeAttribute(k) { delete this.a[k]; }, getAttribute(k) { return this.a[k] ?? null; },
    getComputedTextLength() { return this.textContent.length * 0.55 * Number(this.a["font-size"] ?? 0.3); },
    appendChild(n) { this.kids.push(n as { a: Record<string, string>; textContent: string }); } });
  const draw = (w: number, d: number, isTight: boolean | null, area = "2 м² ✎", finger = false) => {
    const texts = [txt("Туалет"), txt(area)], tips: { textContent: string }[] = [];
    Object.assign(texts[1]!, { style: {} });
    texts[1]!.setAttribute("role", "button"); texts[1]!.setAttribute("tabindex", "0");
    const g = { querySelector: () => null, appendChild: (n: { textContent: string }) => { tips.push(n); return n; } };
    const r = { id: "wc", x: 0, y: 0, w, d }, calls: number[][] = [];
    const env = { rooms: [r], furn: [], wet: [], rugs: [], lines: [], ...(isTight === null ? {} : { tight: (...a: number[]) => { calls.push(a); return isTight; } }) };
    run<void>(`${fn("trInPoly")}\n${cut("function planLabelSteps(", "// PLANTYPO END")}\n${fn("areaPen")}\n${fn("planTypo")}
      planTypo({getScreenCTM:()=>({a:40}),clientWidth:300}, LBL, env);`, {
      env, LBL: [{ r, g, cx: w / 2, cy: d / 2, fs: 0.3, k: 1, area: 1, name: "Туалет", texts }],
      document: { createElementNS: () => { const n = txt(""); return n; } },
      matchMedia: () => ({ matches: finger }),
    });
    return { name: texts[0]!, area: texts[1]!, tips, calls };
  };
  it("тесная: название и площадь спрятаны, остаётся ✎ (tspan data-pen), подсказка — название и площадь без ✎", () => {
    const o = draw(2, 1.5, true);
    expect(o.name.a.display).toBe("none");
    expect(o.area.a.display).toBeUndefined();
    expect(o.area.a["data-pen-only"]).toBe("1");
    expect(o.area.textContent).toBe("");
    expect(o.area.kids.map((k) => [k.a["data-pen"], k.textContent])).toEqual([["1", "✎"]]);
    expect(o.tips.map((x) => x.textContent)).toEqual(["Туалет, 2 м²"]);
    expect(Number(o.area.a["font-size"]) * 40).toBeGreaterThanOrEqual(12);   // карандаш читается
    // ✎ — внутри комнаты
    expect([Number(o.area.a.x) > 0, Number(o.area.a.x) < 2, Number(o.area.a.y) > 0, Number(o.area.a.y) < 1.5]).toEqual([true, true, true, true]);
  });
  it("✎ — в углу комнаты, не в середине: середина остаётся комнатой (нажатие выбирает её)", () => {
    const o = draw(2, 1.5, true);
    const x = Number(o.area.a.x), y = Number(o.area.a.y);
    expect(Math.abs(x - 1) > 0.5 || Math.abs(y - 0.75) > 0.3).toBe(true);
    expect(Math.min(x, 2 - x)).toBeGreaterThan(0.2);   // от стены — не вплотную
  });
  it("палец: у ✎ снимаются role/tabindex (браузер не тянет к нему соседние нажатия), мышь — остаются", () => {
    const f = draw(2, 1.5, true, "2 м² ✎", true), m = draw(2, 1.5, true, "2 м² ✎", false);
    expect([f.area.getAttribute("role"), f.area.getAttribute("tabindex")]).toEqual([null, null]);
    expect([m.area.getAttribute("role"), m.area.getAttribute("tabindex")]).toEqual(["button", "0"]);
  });
  it("решение принимается по габариту комнаты и подписи на экране (px) и площади (px²)", () => {
    const o = draw(2, 1.5, true);
    expect(o.calls).toHaveLength(1);
    const [bw, bh, lw, lh] = o.calls[0]!;
    expect([bw, bh]).toEqual([80, 60]);
    expect(lw!).toBeGreaterThan(0);
    expect(lh!).toBeGreaterThan(0);
  });
  it("не тесная или правило не передано (/demo, встройка): подпись как была — название, площадь, ✎", () => {
    for (const k of [false, null]) {
      const o = draw(2, 1.5, k);
      expect([o.name.a.display, o.area.a.display, o.area.a["data-pen-only"]]).toEqual([undefined, undefined, undefined]);
      expect(o.area.kids.map((x) => x.a["data-pen"] ? "pen" : "num")).toEqual(["num", "pen"]);
    }
  });
  it("площадь без ✎ (править нельзя) — не трогаем даже в тесной комнате", () => {
    const o = draw(2, 1.5, true, "2 м²");
    expect([o.area.a["data-pen-only"], o.area.kids.length]).toEqual([undefined, 0]);
  });
});

describe("areaZones: зона вокруг ✎ — маленькая, остальная комната — комната", () => {
  type Z = { attrs: Record<string, string | number>; setAttribute: (k: string, v: string | number) => void; onclick?: () => void };
  const zone = (room: { x: number; y: number; w: number; d: number }, pen: { left: number; top: number; width: number; height: number }, penOnly = true) => {
    const added: Z[] = [], nameGone: string[] = [];
    const host = { querySelector: () => null, insertBefore: (z: Z) => void added.push(z) };
    const rect = { ...pen, right: pen.left + pen.width, bottom: pen.top + pen.height };
    const name = { getAttribute: () => null, hasAttribute: () => false, setAttribute: () => {}, removeAttribute: (k: string) => void nameGone.push(k), getBoundingClientRect: () => rect };
    const text = { classList: { add: () => {}, remove: () => {} }, __room: room, __name: name, parentNode: host, closest: () => null, getBoundingClientRect: () => rect,
      getAttribute: (k: string) => (k === "data-area" ? "wc" : k === "data-pen-only" && penOnly ? "1" : null) };
    const svg = { clientWidth: 500, getScreenCTM: () => ({ a: 50, d: 50, e: 0, f: 0 }), querySelectorAll: (q: string) => (q === "text[data-area]" ? [text] : []) };
    run<void>(`${cut("const AREA_HIT=", "\n")}\n${fn("areaBox")}\n${fn("areaFit")}\n${fn("areaZones")}\nareaZones(svg);`, {
      svg, window: { matchMedia: () => ({ matches: true }) }, document: { createElementNS: (): Z => ({ attrs: {}, setAttribute(k, v) { this.attrs[k] = v; } }) },
    });
    const z = added[0]!;
    return { z, nameGone, box: z ? (["x", "y", "width", "height"] as const).map((k) => Math.round(Number(z.attrs[k]) * 50)) : [] };
  };
  it("кладовая 58×41 px: зона вокруг ✎ не больше 40 % комнаты, внутри комнаты, рядом остаётся полоса под нажатие комнаты", () => {
    const { z, box, nameGone } = zone({ x: 0, y: 0, w: 1.16, d: 0.82 }, { left: 24, top: 13, width: 10, height: 14 });
    const [x, y, w, h] = box as [number, number, number, number];
    expect(z.attrs["data-area"]).toBe("wc");
    expect(w * h).toBeLessThanOrEqual(0.4 * 58 * 41 + 30);
    expect([x >= 0, y >= 0, x + w <= 58, y + h <= 41]).toEqual([true, true, true, true]);
    expect(x <= 29 && 29 <= x + w && y <= 20 && 20 <= y + h).toBe(true);   // ✎ в зоне
    expect(58 - w).toBeGreaterThanOrEqual(20);
    expect(nameGone).toContain("data-area-name");
  });
  it("санузел 74×82: зона вокруг ✎ — квадрат не больше 44 px и не больше четверти комнаты", () => {
    const { box } = zone({ x: 0, y: 0, w: 1.48, d: 1.64 }, { left: 30, top: 34, width: 10, height: 14 });
    const [, , w, h] = box as [number, number, number, number];
    expect([w, h]).toEqual([39, 39]);
    expect(w * h).toBeLessThanOrEqual(0.3 * 74 * 82);
  });
  it("без data-pen-only — прежние правила зоны (подпись целиком)", () => {
    const { box } = zone({ x: 0, y: 0, w: 6, d: 6 }, { left: 80, top: 80, width: 40, height: 14 }, false);
    expect(box.slice(2)).not.toEqual([39, 39]);
  });
  it("зона ✎ без onclick (иначе браузер на телефоне тянет к ней соседние нажатия); у обычной зоны — есть", () => {
    expect(zone({ x: 0, y: 0, w: 1.16, d: 0.82 }, { left: 24, top: 13, width: 10, height: 14 }).z.onclick).toBeUndefined();
    expect(zone({ x: 0, y: 0, w: 6, d: 6 }, { left: 80, top: 80, width: 40, height: 14 }, false).z.onclick).toBeTypeOf("function");
  });
});

describe("исходник страницы", () => {
  it("правило тесной комнаты передаётся в planTypo, прежний ✎-режим сбрасывается перед каждой раскладкой", () => {
    expect(html).toMatch(/lines:planLines\(svg\), tight:areaTight\}/);
    expect(html).toMatch(/elementsFromPoint\(e\.clientX,e\.clientY\)\)\{if\(n\.closest&&n\.closest\('\[data-tr-wall-h\],\[data-tr-piece-end\]'\)\)return null;/);   // ручка стены и конец куска поверх зоны ✎ — ручка (К12: тяга конца куска на телефоне)
    expect(html).toContain("x.removeAttribute('data-pen-only')");
  });
});
