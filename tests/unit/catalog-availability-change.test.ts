import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { availabilityState } from "@/contracts/catalog-availability";
import { availabilityChangeKind, catalogAvailabilityChange, isNewerChange, sourceErrorCode, type CatalogAvailabilityChange } from "@/contracts/catalog-availability-change";

// Z4200 · плана Астры №1051: событие «наличие изменилось» содержит товар, регион, прежнее и новое состояние, время, источник и версию; ошибка источника отличается от отсутствия.
// Проверяется: что верное событие проходит, что без любого из полей не проходит, что сбой источника нельзя выдать за «нет в наличии», что порядок событий определяется версией.

const T1 = "2027-01-01T10:00:00Z";
const T2 = "2027-01-01T11:00:00+03:00";
const changed = (p: Record<string, unknown> = {}) => ({ outcome: "changed", product: { shop_mid: 7, external_id: "A-100" }, region: "moskva", from: "in_stock", to: "out_of_stock", at: T1, source: { kind: "page", ref: "hoff.ru" }, version: 3, ...p });
const failed = (p: Record<string, unknown> = {}) => ({ outcome: "source_error", product: { shop_mid: 7, external_id: "A-100" }, region: "moskva", from: "in_stock", error: { code: "timeout" }, at: T1, source: { kind: "page" }, version: 4, ...p });
const ok = (v: unknown): boolean => catalogAvailabilityChange.safeParse(v).success;
const parse = (v: unknown): CatalogAvailabilityChange => catalogAvailabilityChange.parse(v);
const without = (o: Record<string, unknown>, k: string): Record<string, unknown> => Object.fromEntries(Object.entries(o).filter(([key]) => key !== k));

describe("изменение наличия: полный набор полей", () => {
  it("верное событие проходит и возвращается без потерь", () => {
    expect(parse(changed())).toEqual(changed());
    expect(parse(failed())).toEqual(failed());
  });

  it("каждое из шести обязательных полей нужно: товар, регион, время, источник, версия, прежнее состояние", () => {
    for (const mk of [changed, failed]) for (const k of ["product", "region", "at", "source", "version", "from", "outcome"]) expect(ok(without(mk(), k)), `${mk.name}: без ${k}`).toBe(false);
    expect(ok(without(changed(), "to")), "изменение без нового состояния").toBe(false);
  });

  it("товар — магазин и внешний номер; одноимённые номера разных магазинов — разные товары", () => {
    expect(ok(changed({ product: { shop_mid: 7 } }))).toBe(false);
    expect(ok(changed({ product: { external_id: "A-100" } }))).toBe(false);
    expect(ok(changed({ product: { shop_mid: 0, external_id: "A-100" } }))).toBe(false);
    expect(ok(changed({ product: { shop_mid: 7, external_id: "A 100" } }))).toBe(false);
    expect(ok(changed({ product: { shop_mid: 7, external_id: "" } }))).toBe(false);
    expect(ok(changed({ product: { shop_mid: 7, external_id: "A-100", name: "Диван" } })), "лишнее поле у товара").toBe(false);
    const a = parse(changed({ product: { shop_mid: 7, external_id: "A-100" } }));
    const b = parse(changed({ product: { shop_mid: 8, external_id: "A-100" } }));
    expect(() => isNewerChange(a, b)).toThrow();
  });

  it("регион — ключ города, а не название", () => {
    expect(ok(changed({ region: "Москва" }))).toBe(false);
    expect(ok(changed({ region: "" }))).toBe(false);
    expect(ok(changed({ region: "Moskva" }))).toBe(false);
    expect(ok(changed({ region: "a".repeat(41) }))).toBe(false);
    expect(ok(changed({ region: "sankt_peterburg" }))).toBe(true);
  });

  it("время — ISO с часовым поясом; версия — целое от 1", () => {
    expect(ok(changed({ at: "2027-01-01" }))).toBe(false);
    expect(ok(changed({ at: "2027-01-01T10:00:00" }))).toBe(false);
    expect(ok(changed({ at: "вчера" }))).toBe(false);
    expect(ok(changed({ at: T2 }))).toBe(true);
    for (const v of [0, -1, 1.5, "3", null]) expect(ok(changed({ version: v })), `version ${String(v)}`).toBe(false);
    expect(ok(changed({ version: 1 }))).toBe(true);
  });

  it("источник — страница или фид; «нет основания» источником быть не может", () => {
    expect(ok(changed({ source: { kind: "feed" } }))).toBe(true);
    expect(ok(changed({ source: { kind: "none" } }))).toBe(false);
    expect(ok(changed({ source: { kind: "мы" } }))).toBe(false);
    expect(ok(changed({ source: { kind: "page", ref: "" } }))).toBe(false);
    expect(ok(changed({ source: { kind: "page", ref: "x".repeat(201) } }))).toBe(false);
    expect(ok(changed({ source: { kind: "page", extra: 1 } }))).toBe(false);
  });

  it("состояния — только из словаря наличия (контракт №128)", () => {
    for (const s of availabilityState.options) expect(ok(changed({ from: "unknown", to: s === "unknown" ? "in_stock" : s })), s).toBe(true);
    expect(ok(changed({ to: "sold_out" }))).toBe(false);
    expect(ok(changed({ from: "нет" }))).toBe(false);
  });

  it("прежнее и новое состояние совпадают — это не изменение", () => {
    for (const s of availabilityState.options) expect(ok(changed({ from: s, to: s })), s).toBe(false);
  });
});

describe("ошибка источника отличается от отсутствия товара", () => {
  it("сбой несёт код и НЕ несёт нового состояния: «нет в наличии» подсунуть нельзя", () => {
    expect(ok(failed({ to: "out_of_stock" }))).toBe(false);
    expect(ok(failed({ to: "unknown" }))).toBe(false);
    expect(ok(without(failed(), "error"))).toBe(false);
    expect(ok(failed({ error: {} }))).toBe(false);
  });

  it("код сбоя — из закрытого списка; «нет в наличии», «404» и «gone» кодом сбоя быть не могут", () => {
    for (const c of sourceErrorCode.options) expect(ok(failed({ error: { code: c, message: "пояснение" } })), c).toBe(true);
    expect(sourceErrorCode.options).toEqual(["timeout", "challenge", "no_signal", "http_error", "parse_error"]);
    for (const c of ["out_of_stock", "gone", "not_found", "404", "unknown", ""]) expect(ok(failed({ error: { code: c } })), c).toBe(false);
    expect(ok(failed({ error: { code: "timeout", message: "" } }))).toBe(false);
    expect(ok(failed({ error: { code: "timeout", message: "x".repeat(201) } }))).toBe(false);
  });

  it("событие «изменилось» не принимает поле ошибки (нельзя смешать два исхода)", () => {
    expect(ok(changed({ error: { code: "timeout" } }))).toBe(false);
    expect(ok(changed({ outcome: "source_error" }))).toBe(false);
    expect(ok(failed({ outcome: "changed" }))).toBe(false);
  });

  it("смысл для потребителя: потеря, возврат, неизвестно, сбой — четыре разных вида", () => {
    expect(availabilityChangeKind(parse(changed({ to: "out_of_stock" })))).toBe("lost");
    expect(availabilityChangeKind(parse(changed({ from: "out_of_stock", to: "in_stock" })))).toBe("restored");
    expect(availabilityChangeKind(parse(changed({ to: "unknown" })))).toBe("unknown");
    for (const c of sourceErrorCode.options) expect(availabilityChangeKind(parse(failed({ error: { code: c } }))), c).toBe("source_error");
    for (const from of availabilityState.options) expect(availabilityChangeKind(parse(failed({ from }))), `from ${from}`).not.toBe("lost");
  });
});

describe("порядок событий одной пары «товар × регион»", () => {
  it("больше версия — свежее, даже если время раньше; равная версия — решает время", () => {
    const old = parse(changed({ version: 3, at: "2027-01-01T12:00:00Z" }));
    const fresh = parse(changed({ version: 4, at: "2027-01-01T09:00:00Z", from: "out_of_stock", to: "in_stock" }));
    expect(isNewerChange(fresh, old)).toBe(true);
    expect(isNewerChange(old, fresh)).toBe(false);
    const a = parse(changed({ version: 5, at: "2027-01-01T10:00:00Z" }));
    const b = parse(changed({ version: 5, at: "2027-01-01T10:00:01Z" }));
    expect(isNewerChange(b, a)).toBe(true);
    expect(isNewerChange(a, b)).toBe(false);
    expect(isNewerChange(a, a)).toBe(false);
  });

  it("часовые пояса сравниваются по моменту, а не по тексту", () => {
    const a = parse(changed({ version: 5, at: "2027-01-01T10:00:00Z" }));
    const b = parse(changed({ version: 5, at: "2027-01-01T12:30:00+03:00" }));
    expect(isNewerChange(b, a)).toBe(false);
    expect(isNewerChange(a, b)).toBe(true);
  });

  it("разные регионы одного товара не сравниваются", () => {
    expect(() => isNewerChange(parse(changed()), parse(changed({ region: "spb" })))).toThrow();
  });

  // Z4200 круг 2 (правки r14): «разные товары одного магазина».
  it("разные товары ОДНОГО магазина и региона тоже не сравниваются (r14 п.1)", () => {
    const a = parse(changed({ product: { shop_mid: 7, external_id: "A-100" } }));
    const b = parse(changed({ product: { shop_mid: 7, external_id: "A-101" } }));
    expect(() => isNewerChange(a, b)).toThrow();
    expect(() => isNewerChange(b, a)).toThrow();
  });
});

describe("границы описания (Z4200 круг 2, правки r14)", () => {
  it("у сбоя источника лишнее поле в error не проходит (r14 п.2)", () => {
    expect(ok(failed({ error: { code: "timeout", lost: true } }))).toBe(false);
    expect(ok(failed({ error: { code: "timeout", message: "долго" } }))).toBe(true);
  });

  it("внешний номер — до 120 знаков: 120 проходит, 121 нет (r14 п.3)", () => {
    expect(ok(changed({ product: { shop_mid: 7, external_id: "a".repeat(120) } }))).toBe(true);
    expect(ok(changed({ product: { shop_mid: 7, external_id: "a".repeat(121) } }))).toBe(false);
  });

  it("ключ региона — от двух знаков: «m» не проходит, «mo» проходит (r14 п.4)", () => {
    expect(ok(changed({ region: "m" }))).toBe(false);
    expect(ok(changed({ region: "mo" }))).toBe(true);
  });

  it("версия — до 2 000 000 000: граница проходит, на единицу больше нет (r14 п.5)", () => {
    expect(ok(changed({ version: 2_000_000_000 }))).toBe(true);
    expect(ok(changed({ version: 2_000_000_001 }))).toBe(false);
    expect(ok(failed({ version: 2_000_000_001 }))).toBe(false);
  });
});

describe("согласованность с источниками правды", () => {
  const src = (p: string): string => readFileSync(new URL(`../../${p}`, import.meta.url), "utf8");

  it("состояния и основания — те же, что в таблице наличия по городам", () => {
    const sql = src("tools/scout/020-gorod-nalichie.sql");
    for (const s of availabilityState.options) expect(sql, s).toContain(`'${s}'`);
    expect(sql).toMatch(/basis\s+text\s+check \(basis in \('page', 'feed'\)\)/);
    expect(sql).toMatch(/primary key \(shop_mid, external_id, city\)/);
  });

  it("ключ региона — как ключи реестра городов", () => {
    const reg = JSON.parse(src("tools/scout/rules/cities.json")) as { cities: Record<string, unknown> };
    for (const k of Object.keys(reg.cities)) expect(ok(changed({ region: k })), k).toBe(true);
  });

  it("коды сбоя, взятые из проверки страницы, есть в списке контракта", () => {
    const py = src("tools/scout/stock_check.py");
    for (const c of ["challenge", "timeout", "no_signal"]) {
      expect(py, c).toContain(`'${c}'`);
      expect(sourceErrorCode.options, c).toContain(c);
    }
  });
});
