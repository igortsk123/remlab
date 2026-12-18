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
  const tight = (bw: number, bh: number, lw: number, lh: number, A: number, finger: boolean) =>
    run<boolean>(`${cut("const AREA_HIT=", "\n")}\n${fn("areaBox")}\n${fn("areaTight")}\nreturn areaTight(${bw},${bh},${lw},${lh},${A},${finger});`, {});
  it("телефон, лист z47-001: кладовая и санузел — тесные; прихожая, кухня, гостиная, балкон — нет", () => {
    expect(tight(58, 41, 40, 14, 2344, true)).toBe(true);     // кладовая
    expect(tight(74, 82, 46, 28, 6144, true)).toBe(true);     // санузел
    expect(tight(85, 114, 46, 30, 7952, true)).toBe(false);   // прихожая
    expect(tight(143, 116, 46, 30, 15891, true)).toBe(false); // кухня
    expect(tight(142, 230, 43, 30, 32671, true)).toBe(false); // гостиная
    expect(tight(165, 53, 46, 28, 7282, true)).toBe(false);   // балкон: места под нажатие хватает
  });
  it("ПК: места больше — санузел с подписью не тесный, кладовая 104×72 тесная", () => {
    expect(tight(133, 148, 59, 32, 19637, false)).toBe(false);
    expect(tight(104, 72, 59, 32, 7491, false)).toBe(true);
    expect(tight(256, 208, 59, 32, 50789, false)).toBe(false);
  });
  it("одно правило для всех — зависит от места на экране, не от числа м²: та же комната 2 м² на крупном плане не тесная", () => {
    expect(tight(58, 41, 40, 14, 2344, false)).toBe(true);
    expect(tight(232, 164, 40, 14, 37500, false)).toBe(false);
  });
  it("крошечная комната (правка только по площади) — всегда тесная", () => {
    expect(tight(40, 30, 34, 14, 1200, true)).toBe(true);
  });
});

describe("planTypo: у тесной комнаты остаётся один ✎, у обычной — подпись как была", () => {
  type Txt = { textContent: string; a: Record<string, string>; kids: { a: Record<string, string>; textContent: string }[]; setAttribute(k: string, v: unknown): void; removeAttribute(k: string): void; getAttribute(k: string): string | null; getComputedTextLength(): number; appendChild(n: unknown): void };
  const txt = (textContent: string): Txt => ({ textContent, a: {}, kids: [],
    setAttribute(k, v) { this.a[k] = String(v); }, removeAttribute(k) { delete this.a[k]; }, getAttribute(k) { return this.a[k] ?? null; },
    getComputedTextLength() { return this.textContent.length * 0.55 * Number(this.a["font-size"] ?? 0.3); },
    appendChild(n) { this.kids.push(n as { a: Record<string, string>; textContent: string }); } });
  const draw = (w: number, d: number, isTight: boolean | null, area = "2 м² ✎") => {
    const texts = [txt("Туалет"), txt(area)], tips: { textContent: string }[] = [];
    const g = { querySelector: () => null, appendChild: (n: { textContent: string }) => { tips.push(n); return n; } };
    const r = { id: "wc", x: 0, y: 0, w, d }, calls: number[][] = [];
    const env = { rooms: [r], furn: [], wet: [], rugs: [], lines: [], ...(isTight === null ? {} : { tight: (...a: number[]) => { calls.push(a); return isTight; } }) };
    run<void>(`${fn("trInPoly")}\n${cut("function planLabelSteps(", "// PLANTYPO END")}\n${fn("areaPen")}\n${fn("planTypo")}
      planTypo({getScreenCTM:()=>({a:40}),clientWidth:300}, LBL, env);`, {
      env, LBL: [{ r, g, cx: w / 2, cy: d / 2, fs: 0.3, k: 1, area: 1, name: "Туалет", texts }],
      document: { createElementNS: () => { const n = txt(""); return n; } },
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
  it("решение принимается по габариту комнаты и подписи на экране (px) и площади (px²)", () => {
    const o = draw(2, 1.5, true);
    expect(o.calls).toHaveLength(1);
    const [bw, bh, lw, lh, A] = o.calls[0]!;
    expect([bw, bh, A]).toEqual([80, 60, 4800]);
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
    expect(html).toMatch(/lines:planLines\(svg\), tight:\(bw,bh,lw,lh,A\)=>areaTight\(/);
    expect(html).toContain("x.removeAttribute('data-pen-only')");
  });
});
