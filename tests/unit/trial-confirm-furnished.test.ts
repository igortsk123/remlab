import { describe, expect, it } from "vitest";
import { furnishedVersion } from "@/lib/trial/repo-confirm";

// «Всё верно» без правок закрывается сразу только над версией режима 2 с собранной мебелью (план fon-try-07, Ф2а); всё прочее — прежняя пересборка.
const rooms = (...states: string[]) => states.map((furniture_state, i) => ({ id: `r${i}`, furniture_state }));
const good = { trial: { complete: true, mebel_znachki: true }, apartment_rooms: rooms("ready", "refused", "not_furnished") };

describe("furnishedVersion", () => {
  it("мебель собрана: готовые, честные отказы и «не обставляем» — окончательные состояния", () => {
    expect(furnishedVersion(good)).toBe(true);
  });
  it("версия «стены»: комната ждёт подтверждения — нет", () => {
    expect(furnishedVersion({ ...good, apartment_rooms: rooms("ready", "awaiting_confirm") })).toBe(false);
  });
  it("подбор идёт или комната ждёт проверки — нет", () => {
    expect(furnishedVersion({ ...good, apartment_rooms: rooms("pending") })).toBe(false);
    expect(furnishedVersion({ ...good, apartment_rooms: rooms("awaiting_check") })).toBe(false);
  });
  it("нет значков режима 2 или не complete — версия старого конвейера, прежний путь", () => {
    expect(furnishedVersion({ ...good, trial: { complete: true } })).toBe(false);
    expect(furnishedVersion({ ...good, trial: { mebel_znachki: true, complete: false } })).toBe(false);
  });
  it("мусор вместо данных и пустой список комнат — нет", () => {
    for (const bad of [null, undefined, "x", 1, {}, { trial: {} }, { ...good, apartment_rooms: [] }, { ...good, apartment_rooms: "x" }]) expect(furnishedVersion(bad)).toBe(false);
  });
});
