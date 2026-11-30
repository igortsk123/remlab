// Контур правленой комнаты (S4 плана try-redaktor-plana-01): чистые функции `lib/trial/room-contour.ts`, форма ручки room-edit (старая форма
// `{w_cm, d_cm}` проходит, контур проверяется), пороги из `plan-editor.json` и тот же предел в миграции `db/init/055`. БД-часть — `_trial-room-edit-db.ts`.
import { promises as fs } from "node:fs";
import path from "node:path";
import { describe, expect, it } from "vitest";
import { trialRoomEditIn } from "@/contracts/trial";
import { contourOut } from "@/lib/trial/repo-plan-status";
import { boxOf, checkContour, contourAreaM2, polyAreaCm2, sameContour, scaleContour, type Pt } from "@/lib/trial/room-contour";
import PLAN_EDITOR from "@/tools/scout/rules/plan-editor.json";

const RECT: Pt[] = [[0, 0], [380, 0], [380, 552], [0, 552]];
const L_KITCHEN: Pt[] = [[0, 500], [626, 500], [626, 650], [300, 650], [300, 802], [0, 802]];     // Г-образная: 13,95 м² при охвате 18,9 м²

describe("площадь комнаты — одна формула", () => {
  it("прямоугольник — Ш × Д до сотых (S3: 3,8 × 5,52 = 20,98), Г-образная — по контуру", () => {
    expect(contourAreaM2(RECT)).toBe(20.98);
    expect(polyAreaCm2(L_KITCHEN) / 1e4).toBe(13.95);
    expect(contourAreaM2(L_KITCHEN)).toBe(13.95);
    expect(boxOf(L_KITCHEN)).toEqual({ x: 0, y: 500, w: 626, d: 302 });
  });
  it("стороны Г-образной +10 %: площадь контура × 1,21, не Ш × Д охвата", () => {
    const big = scaleContour(L_KITCHEN, 626 * 1.1, 302 * 1.1);
    expect(contourAreaM2(big)).toBe(16.88);
    expect(contourAreaM2(big)).not.toBe(Math.round((626 * 1.1 * 302 * 1.1) / 100) / 100);
  });
  it("скошенный на ≤ 3 % угол — всё ещё прямоугольник (rect_tol)", () => {
    const near: Pt[] = [[0, 0], [400, 0], [400, 295], [395, 300], [0, 300]];
    expect(contourAreaM2(near)).toBe(12);
  });
});

describe("checkContour", () => {
  it("годный контур → охват и площадь считает сервер", () => {
    expect(checkContour(RECT)).toEqual({ ok: true, bbox: { x: 0, y: 0, w: 380, d: 552 }, areaM2: 20.98 });
  });
  it("сторона охвата < 0,5 м → side_min; > 50 м → side_max", () => {
    expect(checkContour([[0, 0], [49, 0], [49, 300], [0, 300]])).toEqual({ ok: false, error: "side_min" });
    expect(checkContour([[0, 0], [5001, 0], [5001, 300], [0, 300]])).toEqual({ ok: false, error: "side_max" });
  });
  it("самопересечение, нулевая площадь, повторная точка, нечисла, мало и много вершин → bad_contour", () => {
    expect(checkContour([[0, 0], [300, 300], [300, 0], [0, 300]])).toEqual({ ok: false, error: "bad_contour" });          // «бантик»
    expect(checkContour([[0, 0], [100, 0], [200, 0]])).toEqual({ ok: false, error: "bad_contour" });
    expect(checkContour([[0, 0], [0, 0], [300, 0], [300, 300]])).toEqual({ ok: false, error: "bad_contour" });
    expect(checkContour([[0, 0], [NaN, 0], [300, 300]])).toEqual({ ok: false, error: "bad_contour" });
    expect(checkContour([[0, 0], [300, 0]])).toEqual({ ok: false, error: "bad_contour" });
    const many: Pt[] = Array.from({ length: PLAN_EDITOR.contour_max_vertices + 1 }, (_, i): Pt => [Math.cos(i) * 300 + 500, Math.sin(i) * 300 + 500]);
    expect(checkContour(many)).toEqual({ ok: false, error: "bad_contour" });
  });
  it("тяга общей стены: два смежных прямоугольника — сумма площадей та же; сторона меньше 0,5 м — отказ", () => {
    const a: Pt[] = [[0, 0], [550, 0], [550, 400], [0, 400]], b: Pt[] = [[550, 0], [800, 0], [800, 400], [550, 400]];
    const sum = (checkContour(a) as { areaM2: number }).areaM2 + (checkContour(b) as { areaM2: number }).areaM2;
    expect(sum).toBe(32);
    expect(checkContour([[0, 0], [30, 0], [30, 400], [0, 400]])).toEqual({ ok: false, error: "side_min" });
  });
  it("sameContour: допуск 0,5 см по вершине, число вершин то же", () => {
    expect(sameContour(RECT, RECT.map((p): Pt => [p[0] + 0.4, p[1]]))).toBe(true);
    expect(sameContour(RECT, RECT.map((p): Pt => [p[0] + 1, p[1]]))).toBe(false);
    expect(sameContour(RECT, L_KITCHEN)).toBe(false);
    expect(sameContour(RECT, null)).toBe(false);
  });
});

describe("ручка room-edit: форма запроса", () => {
  const base = { k: "A".repeat(22), request_id: "req-12345678", base_version: 3, room: "p0-r0", name: "Кухня", w_cm: 380, d_cm: 552 };
  it("старая форма {w_cm, d_cm} (без контура) проходит", () => {
    expect(trialRoomEditIn.safeParse(base).success).toBe(true);
    expect(trialRoomEditIn.safeParse({ ...base, draft: true }).success).toBe(true);
  });
  it("с контуром проходит; 2 вершины, больше предела и нечисла — нет", () => {
    expect(trialRoomEditIn.safeParse({ ...base, contour: RECT }).success).toBe(true);
    expect(trialRoomEditIn.safeParse({ ...base, contour: [[0, 0], [1, 1]] }).success).toBe(false);
    expect(trialRoomEditIn.safeParse({ ...base, contour: Array.from({ length: PLAN_EDITOR.contour_max_vertices + 1 }, () => [1, 1]) }).success).toBe(false);
    expect(trialRoomEditIn.safeParse({ ...base, contour: [[0, 0], [1, "x"], [2, 2]] }).success).toBe(false);
  });
});

describe("GET edits: контур строки правки → страница", () => {
  it("список пар чисел (в т.ч. строкой jsonb) → контур; нет / не контур → null", () => {
    expect(contourOut(RECT)).toEqual(RECT);
    expect(contourOut(JSON.stringify(RECT))).toEqual(RECT);
    for (const bad of [null, undefined, [], [[0, 0], [1, 1]], [[0, 0], [1, 1], [2, "x"]], "не json", { a: 1 }]) expect(contourOut(bad), String(bad)).toBeNull();
  });
});

describe("пороги и миграция", () => {
  it("plan-editor.json: числа есть, у каждого `_why`", () => {
    for (const k of ["side_min_cm", "side_max_cm", "wall_gap_cm", "snap_cm", "contour_max_vertices", "rect_tol"] as const) {
      expect(typeof PLAN_EDITOR[k], k).toBe("number");
      expect(String((PLAN_EDITOR as Record<string, unknown>)[`_${k}`] ?? "").length, `_${k}`).toBeGreaterThan(20);
    }
  });
  it("db/init/055: предел вершин в check — тот же, что в plan-editor.json; только добавление", async () => {
    const sql = await fs.readFile(path.join(process.cwd(), "db/init/055-trial-room-contour.sql"), "utf8");
    expect(sql).toContain(`between 3 and ${PLAN_EDITOR.contour_max_vertices}`);
    expect(sql).toContain("add column if not exists contour jsonb");
    expect(sql.replace(/^--.*$/gm, "")).not.toMatch(/\b(drop table|delete from|truncate|drop column)\b/i);
  });
});
