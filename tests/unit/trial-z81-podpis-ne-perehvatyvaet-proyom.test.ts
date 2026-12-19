import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// Z81 (p7, телефон 375): поле вокруг подписи комнаты съедало тап по двери/окну рядом — вместо выбора проёма открывалась правка площади.
// Код — прямо из `flat215-demo/index.html`: areaAt, areaOpenWins, troOpPick, troRoomNearPx, troTarget; геометрия — заглушки в px экрана (масштаб 1).
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const fnBody = (name: string): string => {
  const a = html.indexOf(`function ${name}(`);
  let d = 0;
  for (let i = html.indexOf("{", a); i < html.length; i++) {
    if (html[i] === "{") d++;
    if (html[i] === "}" && --d === 0) return html.slice(a, i + 1);
  }
  return "";
};
const line = (start: string): string => { const a = html.indexOf(start); return html.slice(a, html.indexOf("\n", a)); };
const src = [fnBody("troOpPick"), line("const troRoomNearPx="), line("const troTarget="), fnBody("areaOpenWins"), fnBody("areaAt")].join("\n");

type Box = { left: number; top: number; right: number; bottom: number };
type Pt = [number, number];
type Op = { removed?: boolean; E: Pt[] };
const segDist = (p: Pt, a: Pt, b: Pt): number => {
  const dx = b[0] - a[0], dy = b[1] - a[1], l2 = dx * dx + dy * dy || 1;
  const t = Math.max(0, Math.min(1, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / l2));
  return Math.hypot(p[0] - a[0] - t * dx, p[1] - a[1] - t * dy);
};
const el = (attrs: Record<string, string>, box: Box) => ({
  hasAttribute: (k: string) => k in attrs, getAttribute: (k: string) => attrs[k] ?? null, getBoundingClientRect: () => box, closest: function () { return this; },
});

// подпись «Спальня» (текст 100…160 × 100…130) и её поле нажатия 76…184 × 76…154 (до 64×56 + поля, как на телефоне)
const label = el({ "data-area": "r1" }, { left: 100, top: 100, right: 160, bottom: 130 });
const zone = el({ "data-area": "r1", "data-area-hit": "1" }, { left: 76, top: 76, right: 184, bottom: 154 });
const svgOf = () => {
  const els = [label, zone];
  return {
    contains: () => true, hasAttribute: (k: string) => k === "data-tr-op-svg", querySelectorAll: () => els,
    getScreenCTM: () => ({ a: 1, d: 1, e: 0, f: 0, inverse: () => ({}) }),
    createSVGPoint: () => { const p = { x: 0, y: 0, matrixTransform: () => ({ x: p.x, y: p.y }) }; return p; },
  };
};
// ops — проёмы (концы сегмента в px), wall — расстояние до стены в см·100 (px = d/100), finger — телефон
const areaAt = (x: number, y: number, o: { ops?: Op[]; wall?: number; on?: boolean; target?: unknown } = {}): unknown => {
  const TRO = { on: o.on ?? true, ops: Object.fromEntries((o.ops ?? []).map((p, i) => ["o" + i, p])) };
  const f = new Function("TRO", "troEnds", "trSegDist", "troWallAt", "troFinger", "troHitPx", "TRO_ROOM_NEAR", "TRO_HIT_TIE", "document", `${src}\nreturn areaAt;`)(
    TRO, (op: Op) => op.E, segDist, () => (o.wall == null ? null : { edge: { d: o.wall } }), () => true, () => 40, 12, 6, { elementsFromPoint: () => [] });
  return (f as (s: unknown, e: unknown) => unknown)(svgOf(), { clientX: x, clientY: y, target: o.target ?? zone });
};
const door: Op = { E: [[120, 150], [170, 150]] };   // дверь под подписью: зазор от текста (низ 130) 20 px, внутри поля нажатия

describe("поле подписи комнаты не перехватывает проём рядом (Z81)", () => {
  it("тап по двери в поле подписи — подпись не берёт нажатие, его получает выбор проёма", () => {
    expect(areaAt(140, 152, { ops: [door] })).toBeNull();      // на самой двери
    expect(areaAt(140, 146, { ops: [door] })).toBeNull();      // 4 px над дверью, всё ещё внутри 12 px
  });

  it("тап по тексту подписи (его рамке) — правка площади, даже если проём рядом", () => {
    const near: Op = { E: [[100, 128], [160, 128]] };           // проём прямо под текстом
    expect(areaAt(130, 120, { ops: [near] })).toBe(zone);                    // цель — поле, но точка внутри рамки текста
    expect(areaAt(130, 120, { ops: [near], target: label })).toBe(label);    // сам текст
  });

  it("тап в поле далеко от проёма (дальше порога) — правка площади, как раньше", () => {
    expect(areaAt(90, 90, { ops: [door] })).toBe(zone);
    expect(areaAt(140, 137, { ops: [door] })).toBe(zone);      // 13 px до двери — дальше порога 12, это подпись
  });

  it("у ближней стены (стена ближе проёма) — подпись, как раньше: уступает только проём", () => {
    expect(areaAt(140, 142, { ops: [door], wall: 100 })).toBe(zone);   // стена 1 px, проём 8 px → выбор стены, не проёма
  });

  it("убранный проём не считается", () => {
    expect(areaAt(140, 152, { ops: [{ ...door, removed: true }] })).toBe(zone);
  });

  it("вне режима правки плана (TRO.on выключен) — подпись, как раньше", () => {
    expect(areaAt(140, 152, { ops: [door], on: false })).toBe(zone);
  });
});

describe("подключение к странице", () => {
  it("troDown берёт проём/стену через ту же troOpPick и тот же порог, что и areaAt", () => {
    const d = fnBody("troDown");
    expect(d).toContain("troOpPick(p,m,tol)");
    expect(d).toContain("troRoomNearPx(rmIn.outdoor)");
    expect(fnBody("areaOpenWins")).toContain("troOpPick(");
    expect(fnBody("areaOpenWins")).toContain("troRoomNearPx(");
  });
  it("строка Z52 обработчика нажатия цела", () => {
    expect(html).toContain("if(areaOn()&&!areaYield()&&areaAt(svg,e))return; e.preventDefault(); troDown(svg,e);");
  });
});
