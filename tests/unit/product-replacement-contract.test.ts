import { describe, expect, it } from "vitest";
import { availabilityVerdict, type CatalogAvailability } from "@/contracts/catalog-availability";
import {
  exclusionSummary,
  replacementAvailability,
  replacementCandidate,
  replacementCriteria,
  replacementExclusionReason,
  replacementResult,
  type ReplacementCandidate,
  type ReplacementResult,
} from "@/contracts/product-replacement";

// Z4201 · плана Астры №1052: контракт подбора замены. Замена бесплатна (TG 2000), причины «не взяли» — закрытый список, «молчание сайта» не путается с «нет в наличии»,
// выбранный товар один, не сам снятый, «в наличии» и с версией модели. Кабинет читает — своей оценки не считает.

const T = "2027-01-01T15:00:00Z";
const criteria = {
  original_product_id: "P-100",
  region: "RU-MOW",
  room_id: "room-1",
  role: "sofa",
  footprint_mm: { width: 2100, depth: 950, height: 850 },
  style: "loft",
  require: { accepted: true, ready: true, available: true },
} as const;
const cand = (p: Partial<ReplacementCandidate> & { product_id: string }): ReplacementCandidate => ({ model_version: "v1", availability: "in_stock", decision: "eligible", reasons: [], ...p });
const chosenRes = (over: Partial<ReplacementResult> = {}): ReplacementResult => ({
  request_id: "req-00000001",
  criteria,
  outcome: "chosen",
  chosen_product_id: "P-200",
  candidates: [
    cand({ product_id: "P-100", decision: "excluded", reasons: ["same_product"], availability: "out_of_stock" }),
    cand({ product_id: "P-200", decision: "chosen" }),
    cand({ product_id: "P-300", decision: "excluded", reasons: ["size_mismatch", "style_mismatch"] }),
    cand({ product_id: "P-400", decision: "excluded", reasons: ["availability_unknown"], availability: "site_silent" }),
  ],
  catalog_version: "cat-2027-01-01",
  decided_at: T,
  billing: { units: 0 },
  ...over,
});
const ok = (v: unknown) => replacementResult.safeParse(v).success;

describe("результат подбора: нормальные случаи", () => {
  it("замена найдена: один выбранный, остальные с причинами", () => {
    expect(replacementResult.safeParse(chosenRes()).success).toBe(true);
  });
  it("подходящей нет — это ответ, а не ошибка; причины видны по каждому", () => {
    const r = chosenRes({
      outcome: "none_suitable",
      chosen_product_id: null,
      candidates: [cand({ product_id: "P-300", decision: "excluded", reasons: ["not_accepted"] }), cand({ product_id: "P-301", decision: "excluded", reasons: ["not_ready", "other_region"] })],
    });
    expect(ok(r)).toBe(true);
    expect(exclusionSummary(r)).toEqual({ not_accepted: 1, not_ready: 1, other_region: 1 });
  });
  it("кандидатов может не быть вовсе: подходящей нет, причин нет", () => {
    expect(ok(chosenRes({ outcome: "none_suitable", chosen_product_id: null, candidates: [] }))).toBe(true);
  });
  it("сводка причин: кандидат с двумя причинами считается в обеих, выбранный и прошедший не считаются, нулей нет", () => {
    expect(exclusionSummary(chosenRes())).toEqual({ same_product: 1, size_mismatch: 1, style_mismatch: 1, availability_unknown: 1 });
  });
});

describe("сводка причин считает только отклонённых", () => {
  it("причины у неотклонённого (такой ответ схема не пропустит) в сводку не попадают", () => {
    const odd = { candidates: [cand({ product_id: "P-1", decision: "eligible", reasons: ["size_mismatch"] }), cand({ product_id: "P-2", decision: "excluded", reasons: ["not_ready"] })] };
    expect(exclusionSummary(odd)).toEqual({ not_ready: 1 });
  });
});

describe("замена бесплатна (TG 2000)", () => {
  it("расход единиц пакета — только 0", () => {
    expect(ok(chosenRes({ billing: { units: 1 } as never }))).toBe(false);
    expect(ok(chosenRes({ billing: { units: -1 } as never }))).toBe(false);
    expect(ok({ ...chosenRes(), billing: undefined })).toBe(false);
  });
});

describe("критерии: допуск модели нельзя ослабить", () => {
  it.each(["accepted", "ready", "available"] as const)("require.%s = false — отказ", (k) => {
    expect(replacementCriteria.safeParse({ ...criteria, require: { ...criteria.require, [k]: false } }).success).toBe(false);
  });
  it("без require — отказ; лишнее поле — отказ", () => {
    expect(replacementCriteria.safeParse({ ...criteria, require: undefined }).success).toBe(false);
    expect(replacementCriteria.safeParse({ ...criteria, lenient: true }).success).toBe(false);
  });
  it("размеры — целые положительные; дробь, ноль и минус отклоняются; размер и стиль можно не задавать", () => {
    expect(replacementCriteria.safeParse({ ...criteria, footprint_mm: { width: 0, depth: 1, height: 1 } }).success).toBe(false);
    expect(replacementCriteria.safeParse({ ...criteria, footprint_mm: { width: 10.5, depth: 1, height: 1 } }).success).toBe(false);
    expect(replacementCriteria.safeParse({ ...criteria, footprint_mm: null, style: null, role: null }).success).toBe(true);
  });
});

describe("кандидат: причина нужна отклонённому и только ему", () => {
  it("отклонён без причины — отказ", () => {
    expect(replacementCandidate.safeParse(cand({ product_id: "P-1", decision: "excluded", reasons: [] })).success).toBe(false);
  });
  it.each(["eligible", "chosen"] as const)("причина у решения «%s» — отказ", (decision) => {
    expect(replacementCandidate.safeParse(cand({ product_id: "P-1", decision, reasons: ["size_mismatch"] })).success).toBe(false);
  });
  it("одна причина дважды — отказ", () => {
    expect(replacementCandidate.safeParse(cand({ product_id: "P-1", decision: "excluded", reasons: ["size_mismatch", "size_mismatch"] })).success).toBe(false);
  });
  it("причина вне закрытого списка — отказ; в списке десять причин", () => {
    expect(replacementCandidate.safeParse({ ...cand({ product_id: "P-1", decision: "excluded" }), reasons: ["просто не понравился"] }).success).toBe(false);
    expect(replacementExclusionReason.options).toHaveLength(10);
  });
  it("выбранный без версии модели или не «в наличии» — отказ", () => {
    expect(replacementCandidate.safeParse(cand({ product_id: "P-1", decision: "chosen", model_version: null })).success).toBe(false);
    for (const availability of ["out_of_stock", "page_gone", "site_silent", "unchecked"] as const) {
      expect(replacementCandidate.safeParse(cand({ product_id: "P-1", decision: "chosen", availability })).success, availability).toBe(false);
    }
  });
  it("отклонённому версия модели не нужна (модели может не быть)", () => {
    expect(replacementCandidate.safeParse(cand({ product_id: "P-1", decision: "excluded", reasons: ["not_ready"], model_version: null })).success).toBe(true);
  });
});

describe("согласованность итога и кандидатов", () => {
  it("«найдена», а выбранного нет или их два — отказ", () => {
    expect(ok(chosenRes({ candidates: [cand({ product_id: "P-300", decision: "eligible" })] }))).toBe(false);
    expect(ok(chosenRes({ candidates: [cand({ product_id: "P-200", decision: "chosen" }), cand({ product_id: "P-201", decision: "chosen" })] }))).toBe(false);
  });
  it("«найдена», а товар в отметке не тот, что выбран среди кандидатов, или отметки нет — отказ", () => {
    expect(ok(chosenRes({ chosen_product_id: "P-300" }))).toBe(false);
    expect(ok(chosenRes({ chosen_product_id: null }))).toBe(false);
  });
  it("замена не может быть самим снятым товаром", () => {
    const r = chosenRes({ chosen_product_id: "P-100", candidates: [cand({ product_id: "P-100", decision: "chosen" })] });
    expect(ok(r)).toBe(false);
  });
  it("«подходящей нет», а выбранный есть или отметка стоит — отказ", () => {
    expect(ok(chosenRes({ outcome: "none_suitable" }))).toBe(false);
    expect(ok(chosenRes({ outcome: "none_suitable", candidates: [cand({ product_id: "P-300", decision: "eligible" })] }))).toBe(false);
  });
  it("«подходящей нет», отметки выбранного нет, но среди кандидатов выбранный — отказ (ответ противоречит сам себе)", () => {
    const r = chosenRes({ outcome: "none_suitable", chosen_product_id: null });
    expect(r.candidates.some((c) => c.decision === "chosen")).toBe(true);
    expect(ok(r)).toBe(false);
  });
  it("сам снятый товар среди кандидатов — только отклонённым по причине «same_product»", () => {
    const base = { outcome: "none_suitable", chosen_product_id: null } as const;
    expect(ok(chosenRes({ ...base, candidates: [cand({ product_id: "P-100", decision: "eligible" })] }))).toBe(false);
    expect(ok(chosenRes({ ...base, candidates: [cand({ product_id: "P-100", decision: "excluded", reasons: ["size_mismatch"] })] }))).toBe(false);
    expect(ok(chosenRes({ ...base, candidates: [cand({ product_id: "P-100", decision: "excluded", reasons: ["same_product"] })] }))).toBe(true);
  });
  it("один товар среди кандидатов дважды — отказ", () => {
    const two = [cand({ product_id: "P-300", decision: "excluded", reasons: ["size_mismatch"] }), cand({ product_id: "P-300", decision: "excluded", reasons: ["not_ready"] })];
    expect(ok(chosenRes({ outcome: "none_suitable", chosen_product_id: null, candidates: two }))).toBe(false);
  });
  it("лишнее поле и неверное время — отказ", () => {
    expect(ok({ ...chosenRes(), price: 5 })).toBe(false);
    expect(ok(chosenRes({ decided_at: "вчера" }))).toBe(false);
  });
});

describe("наличие: тот же словарь, что у каталога, молчание сайта ≠ «нет»", () => {
  const T1 = "2026-12-30T10:00:00Z";
  const make = (p: Partial<CatalogAvailability>): CatalogAvailability => ({ state: "unknown", page_state: "unknown", basis: "feed", evidence_at: null, probe_at: null, ...p });
  it("каждое значение availabilityVerdict() каталога — допустимое наличие кандидата", () => {
    const rows = [
      make({}),
      make({ state: "in_stock", page_state: "alive", basis: "page", evidence_at: T1, probe_at: T1 }),
      make({ state: "out_of_stock", page_state: "alive", basis: "page", evidence_at: T1, probe_at: T1 }),
      make({ page_state: "gone", basis: "page", evidence_at: T1, probe_at: T1 }),
      make({ probe_at: T1 }),
    ];
    const verdicts = rows.map((r) => availabilityVerdict(r));
    expect([...new Set(verdicts)].sort()).toEqual([...replacementAvailability.options].sort());
    for (const v of verdicts) expect(replacementAvailability.safeParse(v).success, v).toBe(true);
  });
  it("«сайт молчит» отклоняется как availability_unknown, «нет в наличии» — как unavailable: это разные причины", () => {
    expect(replacementExclusionReason.options).toContain("availability_unknown");
    expect(replacementExclusionReason.options).toContain("unavailable");
    expect(replacementAvailability.safeParse("неизвестно").success).toBe(false);
  });
});
