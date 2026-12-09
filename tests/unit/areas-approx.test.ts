import { readFileSync } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { contourM2, editArea, estimateByDims, recalcApprox, type ApproxRoom } from "@/lib/trial/areas-approx";
import RULES from "@/tools/scout/rules/ploshchadi-primernye.json";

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

// area = null → length × width, area_approx=true, area_by="код" (e038: лист без печатных площадей) — те же проверки в tests/floorplan/test_ploshchadi_primernye.py.
const E038 = JSON.parse(readFileSync(path.join(root, "tests/fixtures/e038-opus-komnaty.json"), "utf8")) as { rooms: ApproxRoom[]; want_area: Record<string, number> };

describe("оценка площади по length × width, где нейросеть дала null", () => {
  it("e038: все 8 комнат — примерные, area_by «код», вход не тронут", () => {
    const res = recalcApprox(E038.rooms, null);
    expect(res.check).toBe(false);
    expect(res.why).toBeNull();
    for (const r of res.rooms) {
      expect(r.area).toBeCloseTo(E038.want_area[String(r.id)]!, 9);
      expect(r.area_approx).toBe(true);
      expect(r.area_by).toBe("код");
    }
    expect(E038.rooms.every((r) => r.area === null)).toBe(true);
  });

  it("не трогает комнату с площадью и без размеров", () => {
    const rooms: ApproxRoom[] = [
      { id: "a", area: 12.5, area_approx: false, length: 3, width: 3 },
      { id: "b", area: null, length: null, width: 2 },
      { id: "c", area: null, length: 0, width: 2 },
      { id: "d", area: null, length: 2, width: 2.5 },
    ];
    const by = new Map(estimateByDims(rooms).map((r) => [r.id, r]));
    expect(by.get("a")).toEqual(rooms[0]);
    expect(by.get("b")!.area).toBeNull();
    expect(by.get("c")!.area).toBeNull();
    expect(by.get("d")).toMatchObject({ area: 5, area_approx: true, area_by: "код" });
  });

  it("выключатель выключен — как пришли", () => {
    const res = recalcApprox(E038.rooms, null, { enabled: false });
    expect(res.rooms.every((r) => r.area === null && r.area_approx === undefined)).toBe(true);
  });

  it("есть общая площадь и одна точная: остальные делят остаток, сумма сходится", () => {
    const rooms = E038.rooms.map((r) => ({ ...r }));
    rooms[0]!.area = 12;
    rooms[0]!.area_approx = false;
    const res = recalcApprox(rooms, 100);
    expect(res.check).toBe(false);
    expect(res.rooms[0]!.area).toBe(12);
    expect(res.rooms.reduce((a, r) => a + (r.area as number), 0)).toBeCloseTo(100, 9);
    expect(res.rooms.slice(1).every((r) => r.area_by === "код")).toBe(true);
  });
});
