import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { partnerVector } from "@/contracts/partner-api";
import { floorplanResult } from "@/contracts/trial";
import { labelPoint, mm, partnerVectorOf, vectorSvg } from "@/lib/partner-api/vector";
import { SLED, vectorFixture } from "./_partner-vector-fixture";

// Чертёж партнёра (план partner-api-01 § «Ручки v1» п. 3, § «Защита»; П3): мм с округлением до 10 мм, непрозрачные номера,
// стены — ось и толщина, проёмы — со стеной и стороной открывания, комнаты — контур, тип, площадь; SVG — та же геометрия; следов способа нет.

const fx = floorplanResult.parse(vectorFixture());
const v = partnerVectorOf("job-1", "ref-1", 3, fx);
const f = v.floors[0]!;

describe("чертёж партнёра — JSON", () => {
  it("мм, округление до 10 мм, начало — левый верхний угол геометрии этажа", () => {
    expect([mm(24.6), mm(20.4), mm(0.4), mm(12.5)]).toEqual([250, 200, 0, 130]);
    expect(f.walls[0]).toMatchObject({ a: [0, 0], b: [8000, 0], thickness: 250, exterior: true });   // x 20.4 → начало 0; 820 − 20.4 → 7996 → 8000
    expect(f.rooms[0]!.contour).toEqual([[0, 0], [4000, 0], [4000, 4500], [0, 4500]]);
    expect([...f.walls.flatMap((w) => [...w.a, ...w.b]), ...f.rooms.flatMap((r) => r.contour.flat())].every((n) => n % 10 === 0)).toBe(true);
  });
  it("толщина: агента, иначе по пикселям, иначе 250 / 100 мм", () => {
    expect(f.walls.map((w) => w.thickness)).toEqual([250, 250, 120, 250, 250]);
  });
  it("комнаты: тип (балкон — outdoor), площадь до 0,1 м², «примерная»", () => {
    expect(f.rooms.map((r) => [r.name, r.type, r.areaM2, r.areaApprox])).toEqual([
      ["Гостиная", "living", 18, false], ["Спальня <b>&", "bedroom", 12, true], ["Балкон", "outdoor", 3, false]]);
  });
  it("проёмы: своя стена по оси, сторона открывания — единичный вектор и петля в мм; далёкий — без стены", () => {
    const [d, w, d2, far] = f.openings as [typeof f.openings[number], typeof f.openings[number], typeof f.openings[number], typeof f.openings[number]];
    expect(d).toMatchObject({ type: "door", width: 800, wall: f.walls[2]!.id, swing: { toward: [1, 0], hinge: [4000, 1850] }, leaves: 1 });
    expect(w).toMatchObject({ type: "window", width: 1500, wall: f.walls[1]!.id, swing: null, exterior: true });
    expect(d2).toMatchObject({ leaves: 2, wall: f.walls[3]!.id });
    expect(far!.wall).toBeNull();
  });
  it("граница привязки проёма к стене: центр в 60 см от оси — эта стена, в 61 см — без стены (мутант V3 приёмки r8)", () => {
    const at = (c: [number, number]) => {
      const r = vectorFixture();
      r.panels[0]!.openings[3]!.c = c;                                     // «далёкий» проём ставим в точку
      return partnerVectorOf("job-1", "ref-1", 3, floorplanResult.parse(r)).floors[0]!;
    };
    const dist = (p: number[], a: number[], b: number[]) => {             // до отрезка, в мм выдачи
      const dx = b[0]! - a[0]!, dy = b[1]! - a[1]!;
      const t = Math.max(0, Math.min(1, ((p[0]! - a[0]!) * dx + (p[1]! - a[1]!) * dy) / (dx * dx + dy * dy)));
      return Math.hypot(p[0]! - a[0]! - t * dx, p[1]! - a[1]! - t * dy);
    };
    for (const [y, want] of [[70, 0], [71, null]] as const) {               // ось стены 0 — y = 10 см; x = 200 см — прочие стены дальше
      const g = at([200, y]);
      const o = g.openings[3]!;
      const d = g.walls.map((w) => dist(o.center, w.a, w.b));
      expect(d[0]).toBe((y - 10) * 10);
      expect(Math.min(...d.slice(1))).toBeGreaterThan(610);
      expect(o.wall).toBe(want === null ? null : g.walls[want]!.id);
    }
  });
  it("номера непрозрачные: устойчивы, у разных заданий разные, без имён и номеров листа", () => {
    expect(partnerVectorOf("job-1", "ref-1", 3, fx)).toEqual(v);
    const other = partnerVectorOf("job-2", "ref-1", 3, fx);
    expect(other.floors[0]!.walls[0]!.id).not.toBe(f.walls[0]!.id);
    const of = other.floors[0]!;
    expect([of.id, ...of.rooms.map((x) => x.id), ...of.openings.map((x) => x.id)].filter((id) => [f.id, ...f.rooms.map((x) => x.id), ...f.openings.map((x) => x.id)].includes(id))).toEqual([]);
    const ids = [f.id, ...f.walls, ...f.openings, ...f.rooms].map((x) => (typeof x === "string" ? x : x.id));
    expect(ids.every((id) => /^[fwor]_[A-Za-z0-9_-]{12}$/.test(id))).toBe(true);
    expect(new Set(ids).size).toBe(ids.length);
    expect(JSON.stringify(v)).not.toMatch(/"id":"(p0|living|bed|balk|p0-r\d)"|p0-r\d/);
  });
  it("закрытый список полей: лишнее поле не проходит", () => {
    expect(partnerVector.safeParse({ ...v, timings: {} }).success).toBe(false);
    expect(partnerVector.safeParse({ ...v, floors: [{ ...f, sheet: {} }] }).success).toBe(false);
    expect(partnerVector.safeParse({ ...v, floors: [{ ...f, rooms: [{ ...f.rooms[0], flags: [] }] }] }).success).toBe(false);
    expect({ planId: v.planId, externalRef: v.externalRef, vectorVersion: v.vectorVersion, units: v.units }).toEqual({ planId: "job-1", externalRef: "ref-1", vectorVersion: 3, units: "mm" });
  });
});

describe("чертёж партнёра — SVG той же геометрии", () => {
  const svg = vectorSvg(v);
  it("каждая стена JSON — линия SVG с теми же концами и толщиной; комнаты — те же контуры", () => {
    for (const w of f.walls) expect(svg).toContain(`<line x1="${w.a[0]}" y1="${w.a[1]}" x2="${w.b[0]}" y2="${w.b[1]}" stroke="#2b2b2b" stroke-width="${w.thickness}"`);
    for (const r of f.rooms) expect(svg).toContain(`d="M${r.contour.map((q) => `${q[0]} ${q[1]}`).join(" L")} Z"`);
    expect(svg).toContain("~12.0 м²");
  });
  it("без метаданных, номеров, сценариев и чужих ссылок; подписи экранированы", () => {
    expect(svg.startsWith('<svg xmlns="http://www.w3.org/2000/svg"')).toBe(true);
    expect(svg).not.toMatch(/<metadata|<!--|<script|<title|<desc|\bid=|data-|href|on[a-z]+=/i);
    for (const x of [...f.walls, ...f.openings, ...f.rooms]) expect(svg).not.toContain(x.id);
    expect(svg).toContain("Спальня &lt;b&gt;&amp;");
    expect(svg).not.toContain("<b>");
  });
  it("подпись Г-образной комнаты — внутри контура (центр рамки снаружи), у прямоугольной — в центре", () => {
    const L: [number, number][] = [[0, 0], [4000, 0], [4000, 1000], [1000, 1000], [1000, 4000], [0, 4000]];
    const { at } = labelPoint(L);
    expect(at[0] <= 1000 || at[1] <= 1000).toBe(true);
    expect(labelPoint([[0, 0], [4000, 0], [4000, 3000], [0, 3000]]).at).toEqual([2000, 1500]);
  });
  it("дверь со стороной открывания — дуга; окно — линия в проёме; проём без стены не рисуется", () => {
    expect((svg.match(/ A800 800 /g) ?? []).length).toBe(1);
    expect(svg).toContain('stroke-width="20"');
  });
});

describe("чертёж партнёра — следов способа нет", () => {
  it("в JSON и SVG нет служебных слов и полей конвейера", () => {
    const out = (JSON.stringify(v) + vectorSvg(v)).toLowerCase();
    for (const w of SLED) expect(out, w).not.toContain(w.toLowerCase());
  });
  it("настоящий план из теста /try (без осей стен): комнаты и проёмы есть, мебель и служебное — нет", () => {
    const steny = JSON.parse(readFileSync(path.join(process.cwd(), "tests/unit/fixtures/trial-plan-steny.json"), "utf8")) as Record<string, unknown[]>;
    const base = vectorFixture() as unknown as Record<string, unknown>;
    const real = floorplanResult.parse({ ...base, panels: (steny.e002 as Record<string, unknown>[]).map((p) => ({ title: "", ...p })) });
    const rv = partnerVectorOf("job-e002", "e002", 1, real);
    expect(rv.floors[0]!.rooms.map((r) => [r.name, r.type])).toEqual([["Прихожая", "hall"], ["Гостиная", "living"], ["Кухня", "kitchen"], ["Санузел", "bathroom"], ["Балкон", "outdoor"]]);
    expect(rv.floors[0]!.walls).toEqual([]);
    expect(rv.floors[0]!.openings.length).toBe(10);
    const out = (JSON.stringify(rv) + vectorSvg(rv)).toLowerCase();
    for (const w of [...SLED, "холодильник", "сушилка", "goods"]) expect(out, w).not.toContain(w.toLowerCase());
  });
});
