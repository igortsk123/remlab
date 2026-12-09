import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { contourM2, editArea, recalcApprox, type ApproxRoom } from "@/lib/trial/areas-approx";
import RULES from "@/tools/floorplan/etazhi/ploshchadi_primernye.json";

// Н8 (план ploshchadi-primernye-01 Ф3): общие примеры — те же гоняет tests/floorplan/test_ploshchadi_primernye.py.
type Case = {
  what: string;
  rooms: ApproxRoom[];
  total: number | null;
  rules?: { enabled?: boolean };
  edit?: { id: string; value: number };
  want: { rejected?: boolean; areas?: Record<string, number>; approx?: Record<string, boolean>; by?: Record<string, string>; check?: boolean; why?: string | null };
};
const root = path.resolve(__dirname, "../..");
const CASES = (JSON.parse(readFileSync(path.join(root, "tests/fixtures/ploshchadi-primernye.json"), "utf8")) as { cases: Case[] }).cases;
const run = (c: Case) => (c.edit ? editArea(c.rooms, c.edit.id, c.edit.value, c.total, c.rules) : recalcApprox(c.rooms, c.total, c.rules));

describe("пересчёт примерных площадей — одно правило с Python", () => {
  it("по умолчанию включён, минимум 0,5 м²", () => {
    expect(RULES.enabled).toBe(true);
    expect(RULES.min_primernaya_m2).toBe(0.5);
  });

  it.each(CASES)("$what", (c) => {
    const res = run(c);
    if (c.want.rejected) return expect(res).toBeNull();
    const by = new Map(res!.rooms.map((r) => [r.id, r]));
    for (const [id, v] of Object.entries(c.want.areas!)) expect(by.get(id)!.area).toBeCloseTo(v, 9);
    for (const [id, v] of Object.entries(c.want.approx ?? {})) expect(by.get(id)!.area_approx).toBe(v);
    for (const [id, v] of Object.entries(c.want.by ?? {})) expect(by.get(id)!.area_by).toBe(v);
    expect(res!.check).toBe(c.want.check);
    expect(res!.why).toBe(c.want.why);
  });

  it.each(CASES.filter((c) => !c.want.rejected))("точные не меняются, вход не тронут: $what", (c) => {
    const before = JSON.parse(JSON.stringify(c.rooms)) as ApproxRoom[];
    const res = run(c)!;
    expect(c.rooms).toEqual(before);
    for (const r0 of before) {
      if (r0.area_approx === true || r0.id === c.edit?.id) continue;
      expect(res.rooms.find((r) => r.id === r0.id)!.area).toBe(r0.area);
    }
  });

  it.each(CASES.filter((c) => !c.want.rejected && !c.edit))("повтор идемпотентен: $what", (c) => {
    const r1 = recalcApprox(c.rooms, c.total, c.rules);
    const r2 = recalcApprox(r1.rooms, c.total, c.rules);
    expect(r2.rooms.map((r) => r.area)).toEqual(r1.rooms.map((r) => r.area));
  });

  it("правка одной примерной: сумма комнат = общей", () => {
    const c = CASES.find((x) => x.what.startsWith("человек поправил примерную B до 25"))!;
    const res = run(c)!;
    expect(res.rooms.reduce((a, r) => a + (r.area as number), 0)).toBeCloseTo(c.total!, 9);
  });

  it("площадь контура", () => {
    expect(contourM2([[0, 0], [4, 0], [4, 5], [0, 5]])).toBe(20);
    expect(contourM2([[0, 0], [1, 1]])).toBe(0);
    expect(contourM2(undefined)).toBe(0);
  });
});
