import { describe, expect, it } from "vitest";
import {
  PLAN_REVISION_REASONS, PLAN_REVISION_REASON_LABEL, PLAN_REVISION_ROOMS_MAX, canApplyPlanRevision, isPlanRevisionRepeat, isPlanRevisionStale,
  parsePlanRevision, planRevisionRooms, type PlanRevision,
} from "@/contracts/plan-revision";

// №1027 (Z4171): запись о правке планировки — исходная и новая версии, затронутые комнаты, причина, исполнитель. Чистые функции, без базы.
const staff = { kind: "staff", staffId: 7, role: "agent" } as const;
const ok = (over: Record<string, unknown> = {}) => ({ requestId: "req-00000001", fromVersion: 3, toVersion: 4, rooms: ["living", "bedroom-1"], reason: "room_edit", actor: staff, ...over });

describe("plan-revision: запись о правке", () => {
  it("верная запись читается как есть: версии, комнаты, причина, исполнитель", () => {
    expect(parsePlanRevision(ok())).toEqual({ requestId: "req-00000001", fromVersion: 3, toVersion: 4, rooms: ["living", "bedroom-1"], reason: "room_edit", actor: staff });
  });

  it("у каждой причины есть подпись для человека; причин ровно столько, сколько действий агента", () => {
    expect([...PLAN_REVISION_REASONS]).toEqual(["room_edit", "opening_edit", "confirm", "furnish", "photos", "auto_replace"]);
    for (const r of PLAN_REVISION_REASONS) expect(PLAN_REVISION_REASON_LABEL[r].length).toBeGreaterThan(3);
  });

  it("версии: новая строго больше исходной; ноль, дробь и минус — нет", () => {
    expect(parsePlanRevision(ok({ fromVersion: 3, toVersion: 3 }))).toBeNull();
    expect(parsePlanRevision(ok({ fromVersion: 4, toVersion: 3 }))).toBeNull();
    expect(parsePlanRevision(ok({ fromVersion: 0, toVersion: 1 }))).toBeNull();
    expect(parsePlanRevision(ok({ fromVersion: 1.5, toVersion: 2 }))).toBeNull();
    expect(parsePlanRevision(ok({ fromVersion: -1, toVersion: 2 }))).toBeNull();
    expect(parsePlanRevision(ok({ fromVersion: 1, toVersion: 2 }))).not.toBeNull();
  });

  it("комнаты: хотя бы одна, без повторов, не больше предела, id комнаты страницы", () => {
    expect(parsePlanRevision(ok({ rooms: [] }))).toBeNull();
    expect(parsePlanRevision(ok({ rooms: ["living", "living"] }))).toBeNull();
    expect(parsePlanRevision(ok({ rooms: ["Living Room"] }))).toBeNull();
    expect(parsePlanRevision(ok({ rooms: Array.from({ length: PLAN_REVISION_ROOMS_MAX + 1 }, (_, i) => `r-${i}`) }))).toBeNull();
    expect(parsePlanRevision(ok({ rooms: Array.from({ length: PLAN_REVISION_ROOMS_MAX }, (_, i) => `r-${i}`) }))).not.toBeNull();
  });

  it("причина: только известная; исполнитель: сотрудник с номером и ролью или система", () => {
    expect(parsePlanRevision(ok({ reason: "refund" }))).toBeNull();
    expect(parsePlanRevision(ok({ actor: { kind: "staff", staffId: 0, role: "agent" } }))).toBeNull();
    expect(parsePlanRevision(ok({ actor: { kind: "staff", staffId: 7, role: "owner" } }))).toBeNull();
    expect(parsePlanRevision(ok({ actor: { kind: "staff", staffId: 7 } }))).toBeNull();
    expect(parsePlanRevision(ok({ actor: { kind: "robot" } }))).toBeNull();
    expect(parsePlanRevision(ok({ actor: { kind: "staff", staffId: 9, role: "admin" } }))).not.toBeNull();
    expect(parsePlanRevision(ok({ actor: { kind: "staff", staffId: 9, role: "accountant" } }))).not.toBeNull();
  });

  it("автозамена товара делает система, остальное — человек (не наоборот)", () => {
    expect(parsePlanRevision(ok({ reason: "auto_replace", actor: { kind: "system" } }))).not.toBeNull();
    expect(parsePlanRevision(ok({ reason: "auto_replace", actor: staff }))).toBeNull();
    for (const reason of PLAN_REVISION_REASONS.filter((r) => r !== "auto_replace")) {
      expect(parsePlanRevision(ok({ reason, actor: staff })), reason).not.toBeNull();
      expect(parsePlanRevision(ok({ reason, actor: { kind: "system" } })), reason).toBeNull();
    }
  });

  it("номер нажатия: 8–64 знака из букв, цифр, «_» и «-»", () => {
    for (const bad of ["", "short", "пробел внутри!", "x".repeat(65)]) expect(parsePlanRevision(ok({ requestId: bad })), bad).toBeNull();
    for (const good of ["abcdefgh", "A_b-c_d-1", "x".repeat(64)]) expect(parsePlanRevision(ok({ requestId: good })), good).not.toBeNull();
    expect(parsePlanRevision({ ...ok(), requestId: undefined })).toBeNull();
    expect(parsePlanRevision(null)).toBeNull();
  });

  it("повтор нажатия — тот же номер; другое нажатие — другой", () => {
    const a = parsePlanRevision(ok())!;
    expect(isPlanRevisionRepeat(a, parsePlanRevision(ok({ fromVersion: 9, toVersion: 10, reason: "confirm" }))!)).toBe(true);
    expect(isPlanRevisionRepeat(a, parsePlanRevision(ok({ requestId: "req-00000002" }))!)).toBe(false);
  });

  it("поверх текущей версии кладётся только правка, сделанная от неё: устаревшая и «из будущего» — нет", () => {
    const from3 = { fromVersion: 3 };
    expect(canApplyPlanRevision(3, from3)).toBe(true);
    expect(canApplyPlanRevision(4, from3)).toBe(false);   // задание ушло вперёд — новое не затираем
    expect(canApplyPlanRevision(2, from3)).toBe(false);   // версии, от которой правили, ещё нет
    expect(canApplyPlanRevision(0, { fromVersion: 0 })).toBe(false);
    expect(canApplyPlanRevision(Number.NaN, from3)).toBe(false);
    expect(isPlanRevisionStale(4, from3)).toBe(true);
    expect(isPlanRevisionStale(3, from3)).toBe(false);
    expect(isPlanRevisionStale(2, from3)).toBe(false);
  });

  it("комнаты нескольких правок: без повторов, в порядке первого появления; пусто — пусто", () => {
    const rev = (rooms: string[]) => ({ rooms }) as Pick<PlanRevision, "rooms">;
    expect(planRevisionRooms([rev(["living", "kitchen"]), rev(["kitchen", "bedroom-1"]), rev(["living"])])).toEqual(["living", "kitchen", "bedroom-1"]);
    expect(planRevisionRooms([])).toEqual([]);
  });
});
