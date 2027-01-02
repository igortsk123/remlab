import { describe, expect, it } from "vitest";
import { REPLACEMENT_CHOICE_LABEL, REPLACEMENT_CHOICE_REASONS, appliedReplacement, replacementHistoryText, type AppliedReplacement } from "@/contracts/replacement-result";

// Z4460 (доделка к Z4205; контракт результата автозамены `contracts/replacement-result.ts`). Тест Z4205 (`replacement-result.test.ts`, его не трогаем) не ловил четыре границы:
// подпись «цвет и материал», длину номера запроса (8…64 знака), время с поясом (без пояса — отказ) и длину версии модели (1…64 знака).
// Для каждой границы: на самой границе принимается, за ней отклоняется, и отказ — с тем же кодом причины и в том же поле, что в контракте (zod 4: `invalid_format` — не по формату,
// `too_small` / `too_big` — не по длине; `path` — где именно). Значения — из контракта, не выдуманные: номер запроса `^[A-Za-z0-9_-]{8,64}$`, версия модели `min(1).max(64)`,
// время `datetime({ offset: true })` (то есть «Z» или «±ЧЧ:ММ»), подпись — `REPLACEMENT_CHOICE_LABEL.color_material`.

const T = "2027-01-01T15:00:00Z";
const done = (over: Partial<AppliedReplacement> = {}): AppliedReplacement => ({
  request_id: "req-00000001",
  room_id: "room-1",
  previous: { product_id: "P-100", model_version: "v3", availability: "out_of_stock" },
  outcome: "chosen",
  replacement: { product_id: "P-200", model_version: "v1" },
  choice_reasons: ["style_match", "size_fit"],
  exclusion_reasons: [],
  placement: "fits",
  decided_at: T,
  billing: { units: 0 },
  ...over,
});
const ok = (v: unknown): boolean => appliedReplacement.safeParse(v).success;
/** Отказы в одном поле: `code` каждой причины — по пути `path` (пусто — принято). */
const codesAt = (v: unknown, path: (string | number)[]): string[] => {
  const r = appliedReplacement.safeParse(v);
  return r.success ? [] : r.error.issues.filter((i) => JSON.stringify(i.path) === JSON.stringify(path)).map((i) => i.code);
};
const text = (n: number, ch = "a"): string => ch.repeat(n);

describe("подпись причины выбора «цвет и материал»", () => {
  it("подпись — ровно та, что в контракте: «близок по цвету и материалу» (её видит владелец в истории тура)", () => {
    expect(REPLACEMENT_CHOICE_LABEL.color_material).toBe("близок по цвету и материалу");
  });
  it("в строке истории причина «цвет и материал» стоит этой подписью, рядом с другой — через запятую, в порядке записи", () => {
    const name = (id: string) => ({ "P-100": "Кресло Альфа", "P-200": "Кресло Бета" })[id] ?? id;
    expect(replacementHistoryText(done({ choice_reasons: ["color_material"] }), name)).toBe(
      "«Кресло Альфа» заменён на «Кресло Бета». Причина — прежнего товара нет в наличии. Выбран: близок по цвету и материалу. Дополнительных списаний нет.",
    );
    expect(replacementHistoryText(done({ choice_reasons: ["size_fit", "color_material", "price_close"] }), name)).toContain(
      "Выбран: близок по размерам, расстановка сохранилась, близок по цвету и материалу, близок по цене.",
    );
  });
  it("причина «color_material» в записи принимается; у каждой причины выбора своя непустая подпись, подписи не повторяются", () => {
    expect(ok(done({ choice_reasons: ["color_material"] }))).toBe(true);
    const labels = REPLACEMENT_CHOICE_REASONS.map((r) => REPLACEMENT_CHOICE_LABEL[r]);
    expect(labels.every((l) => l.trim().length > 0)).toBe(true);
    expect(new Set(labels).size).toBe(REPLACEMENT_CHOICE_REASONS.length);
    expect(Object.keys(REPLACEMENT_CHOICE_LABEL).sort()).toEqual([...REPLACEMENT_CHOICE_REASONS].sort());
  });
});

describe("номер запроса: от 8 до 64 знаков из букв, цифр, «_» и «-»", () => {
  it("8 знаков — принимается; 7 — отказ (не по формату)", () => {
    expect(ok(done({ request_id: text(8) }))).toBe(true);
    expect(ok(done({ request_id: text(7) }))).toBe(false);
    expect(codesAt(done({ request_id: text(7) }), ["request_id"])).toEqual(["invalid_format"]);
    for (const n of [1, 4, 5, 6]) expect(ok(done({ request_id: text(n) }))).toBe(false);      // «от 4 знаков» — не граница: короче 8 нельзя
  });
  it("64 знака — принимается; 65 — отказ (не по формату)", () => {
    expect(ok(done({ request_id: text(64) }))).toBe(true);
    expect(ok(done({ request_id: text(65) }))).toBe(false);
    expect(codesAt(done({ request_id: text(65) }), ["request_id"])).toEqual(["invalid_format"]);
    expect(ok(done({ request_id: text(640) }))).toBe(false);
  });
  it("знаки: буквы обоих регистров, цифры, «_» и «-» — можно; точка, двоеточие, пробел и русская буква — нельзя (у номера товара и комнаты двоеточие и точка разрешены, здесь — нет)", () => {
    expect(ok(done({ request_id: "Req_ID-09" }))).toBe(true);
    for (const bad of ["req.0000001", "req:0000001", "req 0000001", "заявка-0001"]) {
      expect([bad, ok(done({ request_id: bad }))]).toEqual([bad, false]);
      expect([bad, codesAt(done({ request_id: bad }), ["request_id"])]).toEqual([bad, ["invalid_format"]]);
    }
  });
});

describe("время решения: с поясом («Z» или «±ЧЧ:ММ»); без пояса — отказ", () => {
  it("с «Z» и со сдвигом (плюс и минус, с секундами и долями) — принимается", () => {
    for (const t of ["2027-01-01T15:00:00Z", "2027-01-01T15:00:00+03:00", "2027-01-01T15:00:00-05:30", "2027-01-01T15:00:00.123Z", "2027-01-01T15:00:00.123+00:00"]) {
      expect([t, ok(done({ decided_at: t }))]).toEqual([t, true]);
    }
  });
  it("без пояса («по местному», как у базы без зоны) — отказ с причиной «не по формату» в поле decided_at", () => {
    for (const t of ["2027-01-01T15:00:00", "2027-01-01T15:00:00.123", "2027-01-01T15:00"]) {
      expect([t, ok(done({ decided_at: t }))]).toEqual([t, false]);
      expect([t, codesAt(done({ decided_at: t }), ["decided_at"])]).toEqual([t, ["invalid_format"]]);
    }
  });
  it("только дата, пустая строка, число и слова — отказ; поле обязательно", () => {
    for (const t of ["2027-01-01", "", "вчера", "15:00:00Z"]) expect([t, ok(done({ decided_at: t }))]).toEqual([t, false]);
    expect(ok(done({ decided_at: 1798815600 as never }))).toBe(false);
    const { decided_at: _d, ...rest } = done();
    void _d;
    expect(ok(rest)).toBe(false);
  });
});

describe("версия модели: от 1 до 64 знаков — у прежнего и у нового товара", () => {
  const prev = (v: string) => done({ previous: { product_id: "P-100", model_version: v, availability: "out_of_stock" } });
  const next = (v: string) => done({ replacement: { product_id: "P-200", model_version: v } });
  it("1 знак и 64 знака — принимается у обоих", () => {
    for (const v of [text(1), text(64)]) {
      expect([v.length, ok(prev(v))]).toEqual([v.length, true]);
      expect([v.length, ok(next(v))]).toEqual([v.length, true]);
    }
  });
  it("65 знаков — отказ «слишком длинно» (too_big) именно в поле версии модели; «до 640» — не граница", () => {
    for (const n of [65, 100, 640, 641]) {
      expect([n, codesAt(prev(text(n)), ["previous", "model_version"])]).toEqual([n, ["too_big"]]);
      expect([n, codesAt(next(text(n)), ["replacement", "model_version"])]).toEqual([n, ["too_big"]]);
      expect([n, ok(prev(text(n))), ok(next(text(n)))]).toEqual([n, false, false]);
    }
  });
  it("пустая версия — отказ «слишком коротко» (too_small) в том же поле; поле не обязано быть похоже на «v3»: любые 64 знака подходят", () => {
    expect(codesAt(prev(""), ["previous", "model_version"])).toEqual(["too_small"]);
    expect(codesAt(next(""), ["replacement", "model_version"])).toEqual(["too_small"]);
    expect(ok(prev("модель №3 / новая"))).toBe(true);
  });
});
