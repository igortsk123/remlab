// Разрез комнаты новой стеной (Z44 К9а): чистая `splitContour` (`lib/trial/plan-edit.ts`), форма ручки room-edit с `split`, пороги в
// `plan-editor.json` и миграция `db/init/059`. БД-часть (запись пары строк, откат ↶, повтор request_id) — `trial-stena-razrez-db.test.ts`.
import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { trialRoomEditIn } from "@/contracts/trial";
import { splitContour } from "@/lib/trial/plan-edit";
import { polyAreaCm2, type Pt } from "@/lib/trial/room-contour";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";

const RECT: Pt[] = [[0, 0], [600, 0], [600, 400], [0, 400]];
const L_SHAPE: Pt[] = [[0, 0], [600, 0], [600, 200], [300, 200], [300, 500], [0, 500]];       // Г-образная

describe("splitContour — прямоугольник", () => {
  it("вертикальная линия от стены до стены: две части, сумма площадей = исходной", () => {
    const r = splitContour(RECT, [[250, 0], [250, 400]]);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.areaA + r.areaB).toBeCloseTo(polyAreaCm2(RECT), 6);
    expect(r.areaA).toBeGreaterThanOrEqual(r.areaB);
    expect(r.areaB).toBeCloseTo(250 * 400, 6);
    expect(r.a.length).toBe(4);
    expect(r.b.length).toBe(4);
    expect(r.line).toEqual([[250, 0], [250, 400]]);
  });
  it("концы с недолётом ≤ допуска дотягиваются до стены, а не «в воздухе»", () => {
    const r = splitContour(RECT, [[250, 2], [250, 398]]);
    expect(r.ok).toBe(true);
    if (r.ok) expect(r.line).toEqual([[250, 0], [250, 400]]);
  });
  it("конец дальше допуска от стены — отказ split_bad", () => {
    const r = splitContour(RECT, [[250, 0 + PLAN_EDITOR.split_end_tol_cm + 2], [250, 400]]);
    expect(r).toEqual({ ok: false, error: "split_bad" });
  });
  it("оба конца на одной стене — split_bad", () => {
    expect(splitContour(RECT, [[100, 0], [400, 0]])).toEqual({ ok: false, error: "split_bad" });
  });
  it("линия по стене или от угла вдоль стены — split_bad", () => {
    expect(splitContour(RECT, [[0, 0], [600, 0]])).toEqual({ ok: false, error: "split_bad" });
    expect(splitContour(RECT, [[0, 0], [0, 400]])).toEqual({ ok: false, error: "split_bad" });
  });
  it("часть уже side_min_cm — split_small", () => {
    const r = splitContour(RECT, [[PLAN_EDITOR.side_min_cm - 10, 0], [PLAN_EDITOR.side_min_cm - 10, 400]]);
    expect(r).toEqual({ ok: false, error: "split_small" });
  });
  it("часть ровно side_min_cm проходит", () => {
    expect(splitContour(RECT, [[PLAN_EDITOR.side_min_cm, 0], [PLAN_EDITOR.side_min_cm, 400]]).ok).toBe(true);
  });
  it("диагональ из угла в угол — две треугольные части равной площади", () => {
    const r = splitContour(RECT, [[0, 0], [600, 400]]);
    expect(r.ok).toBe(true);
    if (r.ok) { expect(r.a.length).toBe(3); expect(r.areaA).toBeCloseTo(r.areaB, 6); }
  });
  it("проём у конца линии — split_on_opening; проём в стороне — можно", () => {
    const on = splitContour(RECT, [[250, 0], [250, 400]], { openings: [{ c: [270, 0], widthCm: 90 }] });
    expect(on).toEqual({ ok: false, error: "split_on_opening" });
    const off = splitContour(RECT, [[250, 0], [250, 400]], { openings: [{ c: [500, 0], widthCm: 90 }] });
    expect(off.ok).toBe(true);
  });
  it("вырожденная или нечисловая линия — split_bad", () => {
    expect(splitContour(RECT, [[250, 0], [250, 0]])).toEqual({ ok: false, error: "split_bad" });
    expect(splitContour(RECT, [[Number.NaN, 0], [250, 400]])).toEqual({ ok: false, error: "split_bad" });
  });
});

describe("splitContour — Г-образная комната", () => {
  it("линия поперёк «ножки» делит на прямоугольник и Г: обе части с контуром, сумма площадей = исходной", () => {
    const r = splitContour(L_SHAPE, [[0, 350], [300, 350]]);
    expect(r.ok).toBe(true);
    if (!r.ok) return;
    expect(r.areaA + r.areaB).toBeCloseTo(polyAreaCm2(L_SHAPE), 6);
    expect(r.b.length).toBe(4);
    expect(r.areaB).toBeCloseTo(300 * 150, 6);
  });
  it("линия в углу Г (через вершину 300,200 вниз) делит на два прямоугольника", () => {
    const r = splitContour(L_SHAPE, [[300, 200], [300, 500]]);
    expect(r.ok).toBe(false);                                                    // идёт по стене, а не через комнату
    const r2 = splitContour(L_SHAPE, [[300, 200], [0, 200]]);
    expect(r2.ok).toBe(true);
    if (r2.ok) expect(r2.areaA + r2.areaB).toBeCloseTo(polyAreaCm2(L_SHAPE), 6);
  });
  it("линия, уходящая за пределы комнаты (через «вырез» Г), — split_bad", () => {
    expect(splitContour(L_SHAPE, [[450, 0], [150, 500]])).toEqual({ ok: false, error: "split_bad" });
  });
  it("линия через вырез между внутренним углом и дальней стеной не проходит", () => {
    expect(splitContour(L_SHAPE, [[600, 100], [300, 350]])).toEqual({ ok: false, error: "split_bad" });
  });
});

describe("контракт room-edit: split", () => {
  const base = { k: "k".repeat(22), request_id: "r".repeat(22), base_version: 1, room: "p0-r0", name: "Спальня", w_cm: 600, d_cm: 400 };
  it("split только в черновике и без contour", () => {
    const split = { line: [[250, 0], [250, 400]] };
    expect(trialRoomEditIn.safeParse({ ...base, draft: true, split }).success).toBe(true);
    expect(trialRoomEditIn.safeParse({ ...base, split }).success).toBe(false);
    expect(trialRoomEditIn.safeParse({ ...base, draft: true, split, contour: RECT }).success).toBe(false);
  });
  it("форма линии: два конца по два числа", () => {
    expect(trialRoomEditIn.safeParse({ ...base, draft: true, split: { line: [[1, 2]] } }).success).toBe(false);
  });
  it("прежняя форма без split проходит как раньше", () => {
    expect(trialRoomEditIn.safeParse({ ...base }).success).toBe(true);
  });
});

describe("пороги и миграция", () => {
  it("числа разреза — в plan-editor.json; миграция 059 добавляет столбец split", async () => {
    expect(PLAN_EDITOR.split_end_tol_cm).toBeGreaterThan(0);
    expect(PLAN_EDITOR.split_wall_cm).toBeGreaterThan(0);
    const sql = await fs.readFile(path.join(process.cwd(), "db/init/059-trial-room-split.sql"), "utf8");
    expect(sql).toMatch(/add column if not exists split jsonb/);
  });
});
