import { describe, expect, it } from "vitest";
import { etazhiBlock, type EtazhiBlock } from "@/contracts/trial";
import { chertezhLine, chertezhNotes, contourM2 } from "@/lib/trial/owner-check";
import RULES from "@/tools/floorplan/komnaty_rules.json";

// T-pravila-98-dobavki (в): серая «по чертежу» на Э4 — контур комнаты после Opus против таблицы Э2; пороги 7 % комната / 10 % общая из правил.
const sq = (x: number, y: number, w: number, d: number): [number, number][] => [[x, y], [x + w, y], [x + w, y + d], [x, y + d]];
const room = (id: string, name: string, ring: [number, number][], flags: string[] = []) => ({
  id, name, kind: "other", contour: ring, areaM2: 1, flags,
  bbox: { x: Math.min(...ring.map((p) => p[0])), y: Math.min(...ring.map((p) => p[1])), w: Math.max(...ring.map((p) => p[0])) - Math.min(...ring.map((p) => p[0])), d: Math.max(...ring.map((p) => p[1])) - Math.min(...ring.map((p) => p[1])) },
});
const BLOCK = {
  reader: "etazhi", snapshot: { name: "20261128-0400", sha256: "c".repeat(64), date: "28.11.2026 04:00" }, verdict: "ready", verdictText: "", rules: [],
  scale: { status: "area", lin: 0.02 }, sheetSha: "0123456789abcdef", readAt: "2026-11-29T21:00:00Z",
};
const tab = (obshchaya: number | null, komnaty: { n: number; name: string; m2: number }[]): EtazhiBlock =>
  etazhiBlock.parse({ ...BLOCK, tablica: { obshchaya, komnaty } });
// 4×3 = 12 м² «Кухня», 5×4 = 20 м² «Спальня», 3×2 = 6 м² «Балкон» (наружный)
const panels = [{ id: "p1", title: "1", walls: [], openings: [], rooms: [
  room("r1", "Кухня", sq(0, 0, 400, 300)), room("r2", "Спальня", sq(400, 0, 500, 400)), room("r3", "Балкон", sq(900, 0, 300, 200), ["outdoor"]),
] }];
const res = (etazhi: EtazhiBlock | undefined, pl = panels) => ({ panels: pl as never, etazhi });

describe("серая площадь «по чертежу» (в)", () => {
  it("пороги — из правил с объяснением, не из кода; не путать с 3 % строки Д×Ш", () => {
    expect(RULES.chertezh_dopusk_komnata).toBe(0.07);
    expect(RULES.chertezh_dopusk_obshchaya).toBe(0.1);
    expect(String(RULES._why_chertezh)).toMatch(/proverka_dsh_dolya/);
    expect(RULES.proverka_dsh_dolya).toBe(0.03);
  });
  it("площадь контура: 400×300 см = 12 м², обход в любую сторону", () => {
    expect(contourM2(sq(0, 0, 400, 300))).toBeCloseTo(12, 6);
    expect(contourM2([...sq(0, 0, 400, 300)].reverse())).toBeCloseTo(12, 6);
  });
  it("в допуске (в пределах 7 % и 10 %) — серого нет", () => {
    expect(chertezhNotes(res(tab(32, [{ n: 0, name: "Кухня", m2: 12.5 }, { n: 1, name: "Спальня", m2: 21 }])))).toEqual([]);
    expect(chertezhNotes(res(tab(null, [{ n: 0, name: "Кухня", m2: 12.8 }])))).toEqual([]);                            // 6,25 % — в допуске
  });
  it("комната дальше 7 % — серая строка; общая дальше 10 % — серая общая (балкон в сумму не входит)", () => {
    const n = chertezhNotes(res(tab(40, [{ n: 0, name: "Кухня", m2: 9.3 }, { n: 1, name: "Спальня", m2: 20.2 }])));
    expect(n.map((x) => [x.kind, x.name])).toEqual([["room", "Кухня"], ["total", null]]);
    expect(n[0]!.chertezhM2).toBeCloseTo(12, 6);
    expect(n[1]!.chertezhM2).toBeCloseTo(32, 6);
    expect(chertezhLine(n[0]!)).toBe("Кухня: по чертежу 12 м², в таблице 9,3 м²");
    expect(chertezhLine(n[1]!)).toBe("Общая площадь: по чертежу 32 м², в таблице 40 м²");
  });
  it("нет таблицы в результате (старые результаты, путь без Этажей) — пусто; имя не найдено или не одно — не гадаем", () => {
    expect(chertezhNotes(res(undefined))).toEqual([]);
    expect(chertezhNotes(res(tab(null, [{ n: 0, name: "Кладовая", m2: 3 }])))).toEqual([]);
    const two = [{ ...panels[0]!, rooms: [room("a", "Спальня", sq(0, 0, 500, 400)), room("b", "Спальня", sq(600, 0, 300, 300))] }];
    expect(chertezhNotes(res(tab(null, [{ n: 1, name: "Спальня", m2: 50 }]), two))).toEqual([]);
  });
  it("имена сравниваются без регистра, ё/е и знаков; поле tablica проходит проверку результата", () => {
    expect(chertezhNotes(res(tab(null, [{ n: 0, name: "  КУХНЯ. ", m2: 5 }]))).length).toBe(1);
    expect(etazhiBlock.parse(BLOCK).tablica).toBeUndefined();
    expect(etazhiBlock.safeParse({ ...BLOCK, tablica: { obshchaya: 0, komnaty: [] } }).success).toBe(false);
  });
});
