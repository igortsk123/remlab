import { describe, expect, it } from "vitest";

import type { TrialAskDoc } from "@/contracts/trial";
import { checkAreas, FAR_RATIO, SUM_SLACK } from "@/lib/trial/areas-check";

// «Спросить площади» (план try-ploshchadi-01): числа человека — свидетель. Частичные ответы (только общая; общая + 1–2; ≥ 3; ничего),
// «сумма больше общей», расхождение втрое, пределы. Без базы и сети.

const room = (n: number, name: string, areaM2: number | null = null) => ({ n, name, x: 100 * n, y: 200, areaM2 });
const ask = (rooms: ReturnType<typeof room>[], screen: TrialAskDoc["screen"] = "rooms"): TrialAskDoc => ({
  v: 1, screen, rooms, found: rooms.filter((r) => r.areaM2 !== null).length, figures: 0, named: rooms.length, cyr: true,
});
const SIX = ask([room(1, "Кухня"), room(2, "Комната 1"), room(3, "Комната 2"), room(4, "Ванная"), room(5, "Коридор"), room(6, "Кладовка")]);

describe("частичные ответы", () => {
  it("только общая площадь: комнат нет, общая ушла как есть", () => {
    const r = checkAreas(SIX, { total: 45, rooms: [] });
    expect(r).toMatchObject({ ok: true, doubt: null, person: { v: 1, total: 45, rooms: [], doubtful: false } });
  });
  it("общая + 1–2 комнаты: числа привязаны к точке комнаты читателя (номер в списке → x, y)", () => {
    const r = checkAreas(SIX, { total: 45, rooms: [{ n: 1, m2: 9.5 }, { n: 4, m2: 3 }] });
    expect(r).toMatchObject({ ok: true, doubt: null });
    if (r.ok) expect(r.person.rooms).toEqual([{ x: 100, y: 200, m2: 9.5 }, { x: 400, y: 200, m2: 3 }]);
  });
  it("три и больше комнат без общей — принимаются (общая не обязательна)", () => {
    const r = checkAreas(SIX, { total: null, rooms: [{ n: 1, m2: 9 }, { n: 2, m2: 14 }, { n: 3, m2: 12 }] });
    expect(r).toMatchObject({ ok: true, doubt: null, person: { total: null } });
    if (r.ok) expect(r.person.rooms).toHaveLength(3);
  });
  it("ничего не вписано — `empty` (пропуск идёт отдельным skip)", () => {
    expect(checkAreas(SIX, { total: null, rooms: [] })).toEqual({ ok: false, error: "empty" });
    expect(checkAreas(SIX, {})).toEqual({ ok: false, error: "empty" });
  });
  it("подставленное «с плана» и не тронутое — не число человека; поправленное — его", () => {
    const withFound = ask([room(1, "Кухня", 6), room(2, "Комната 1"), room(3, "Ванная", 2.7)], "check");
    expect(checkAreas(withFound, { rooms: [{ n: 1, m2: 6 }, { n: 3, m2: 2.7 }] })).toEqual({ ok: false, error: "empty" });
    const r = checkAreas(withFound, { rooms: [{ n: 1, m2: 7 }, { n: 2, m2: 15 }] });
    expect(r.ok && r.person.rooms.map((x) => x.m2)).toEqual([7, 15]);
  });
  it("общая площадь без вопроса (на листе хватало цифр): комнат нет — принимается только общая", () => {
    const none = ask([], "total");
    expect(checkAreas(none, { total: 52 }).ok).toBe(true);
    expect(checkAreas(none, { rooms: [{ n: 1, m2: 9 }] })).toMatchObject({ ok: false, error: "bad_room" });
  });
});

describe("свидетель, не истина", () => {
  it("сумма комнат больше общей — вопрос «проверьте цифры» с номерами комнат, число не отвергается", () => {
    const r = checkAreas(SIX, { total: 30, rooms: [{ n: 1, m2: 12 }, { n: 2, m2: 20 }] });
    expect(r).toMatchObject({ ok: true, doubt: { why: "sum_gt_total", rooms: [1, 2] }, person: { doubtful: true } });
  });
  it("в пределах округления (≤ 2 %) — не сомнение", () => {
    expect(SUM_SLACK).toBe(1.02);
    expect(checkAreas(SIX, { total: 30, rooms: [{ n: 1, m2: 15 }, { n: 2, m2: 15.3 }] })).toMatchObject({ ok: true, doubt: null });
  });
  it("в сумму идут и найденные «с плана» комнаты", () => {
    const withFound = ask([room(1, "Кухня", 20), room(2, "Комната 1")], "check");
    expect(checkAreas(withFound, { total: 30, rooms: [{ n: 2, m2: 15 }] })).toMatchObject({ doubt: { why: "sum_gt_total", rooms: [1, 2] } });
  });
  it("расхождение втрое с найденным на плане — сомнение по этой комнате", () => {
    expect(FAR_RATIO).toBe(3);
    const withFound = ask([room(1, "Кухня", 6), room(2, "Комната 1")], "check");
    expect(checkAreas(withFound, { rooms: [{ n: 1, m2: 18 }] })).toMatchObject({ ok: true, doubt: { why: "far_from_plan", rooms: [1] } });
    expect(checkAreas(withFound, { rooms: [{ n: 1, m2: 12 }] })).toMatchObject({ ok: true, doubt: null });
    expect(checkAreas(withFound, { rooms: [{ n: 1, m2: 2 }] })).toMatchObject({ ok: true, doubt: { why: "far_from_plan" } });
  });
  it("общая втрое больше всех комнат вместе — сомнение (только когда у всех комнат есть число)", () => {
    const two = ask([room(1, "Кухня"), room(2, "Комната 1")]);
    expect(checkAreas(two, { total: 120, rooms: [{ n: 1, m2: 9 }, { n: 2, m2: 14 }] })).toMatchObject({ doubt: { why: "total_far_from_rooms" } });
    expect(checkAreas(two, { total: 120, rooms: [{ n: 1, m2: 9 }] })).toMatchObject({ doubt: null });
  });
});

describe("пределы и чужие номера", () => {
  it("общая вне 10…5000 и комната вне 0,5…200 — out_of_range с указанием поля", () => {
    expect(checkAreas(SIX, { total: 9 })).toEqual({ ok: false, error: "out_of_range", field: "total" });
    expect(checkAreas(SIX, { total: 5001 })).toEqual({ ok: false, error: "out_of_range", field: "total" });
    expect(checkAreas(SIX, { rooms: [{ n: 2, m2: 0.4 }] })).toEqual({ ok: false, error: "out_of_range", field: "room:2" });
    expect(checkAreas(SIX, { rooms: [{ n: 2, m2: 201 }] })).toEqual({ ok: false, error: "out_of_range", field: "room:2" });
  });
  it("номера, которых нет в вопросе, — bad_room", () => {
    expect(checkAreas(SIX, { rooms: [{ n: 7, m2: 9 }] })).toEqual({ ok: false, error: "bad_room", field: "room:7" });
  });
  it("лишние знаки после запятой округляются до сотых", () => {
    const r = checkAreas(SIX, { rooms: [{ n: 1, m2: 9.456 }] });
    expect(r.ok && r.person.rooms[0]?.m2).toBe(9.46);
  });
});
