import { describe, expect, it } from "vitest";
import { PLAN_EXCLUSION_REASONS, PLAN_EXCLUSION_STAGE, parsePlanSelection, planSelectionChosen, planSelectionSummary } from "@/contracts/plan-selection";
import { replacementAvailability, replacementCandidate, replacementCriteria, replacementExclusionReason } from "@/contracts/product-replacement";

// №1018 (Z4169): в подбор не попадают непринятые модели, неподходящие размеры и недоступные товары — ни для исходного товара, ни для замены (поправка TG 2000, §2.4–2.7: общий допуск).
// Допуск один на всё: принятая владельцем, готовая, доступная модель известных размеров. Здесь он проверяется на записи подбора (`contracts/plan-selection.ts`, №1012)
// и на записи замены (`contracts/product-replacement.ts`, №1052): нарушитель не может быть «выбран» или «допущен», а отклонённый не попадает в список выбранного.
const fp = { width: 2000, depth: 900, height: 800 };
const NOT_IN_STOCK = ["out_of_stock", "page_gone", "site_silent", "unchecked"] as const;
// Какое наличие согласуется с причиной «нет товара» и «наличие неизвестно» (молчание сайта ≠ «нет»).
const AVAIL_FOR: Record<string, string> = { unavailable: "out_of_stock", availability_unknown: "site_silent" };

const cand = (over: Record<string, unknown> = {}) => ({ product_id: "p-1", model_version: "v3", availability: "in_stock", footprint_mm: fp, decision: "chosen", reasons: [], ...over });
const excluded = (id: string, reason: string) =>
  cand({ product_id: id, model_version: null, availability: AVAIL_FOR[reason] ?? "in_stock", decision: "excluded", reasons: [reason] });
const item = (candidates: unknown[], over: Record<string, unknown> = {}) => ({
  role: "sofa", outcome: "chosen", chosen_product_id: "p-1", choice_reason: "style_match", empty_cause: null, processing_failed: false, candidates, ...over,
});
const sel = (...items: unknown[]) => ({
  apartment_version: 2, catalog_version: "cat-1", rules_version: "rules-1", decided_at: "2027-01-02T10:00:00+00:00",
  rooms: [{ room_id: "living", style: "scandinavian", items }],
});
/** Запись с одним выбранным кандидатом `c` и одним допущенным `e`. */
const withTwo = (c: unknown, e: unknown) => sel(item([c, e]));

describe("подбор: нарушитель допуска не попадает ни в «выбранные», ни в «допущенные»", () => {
  it("исходно: выбранный годный товар и допущенный годный — запись верна (контроль, чтобы отказы ниже не были случайными)", () => {
    const s = parsePlanSelection(withTwo(cand(), cand({ product_id: "p-2", decision: "eligible", model_version: "v1" })));
    expect(s).not.toBeNull();
    expect(planSelectionChosen(s!)).toEqual([{ room_id: "living", role: "sofa", product_id: "p-1", model_version: "v3" }]);
  });

  it.each(PLAN_EXCLUSION_REASONS)("товар с причиной отказа «%s» выбранным не бывает", (reason) => {
    expect(parsePlanSelection(sel(item([cand({ reasons: [reason] })])))).toBeNull();
  });

  it.each(PLAN_EXCLUSION_REASONS)("товар с причиной отказа «%s» допущенным не бывает", (reason) => {
    expect(parsePlanSelection(withTwo(cand(), cand({ product_id: "p-2", decision: "eligible", model_version: "v1", reasons: [reason] })))).toBeNull();
  });

  it.each(PLAN_EXCLUSION_REASONS)("отклонённый по «%s» — запись верна, но в список выбранных не попадает", (reason) => {
    const s = parsePlanSelection(withTwo(cand(), excluded("p-2", reason)));
    expect(s, reason).not.toBeNull();
    expect(planSelectionChosen(s!).map((c) => c.product_id)).toEqual(["p-1"]);
    expect(planSelectionSummary(s!)).toMatchObject({ chosen: 1, empty: 0 });
  });

  it("непринятая или не готовая модель: выбрана быть не может, а если все кандидаты такие — предмет пуст с причиной «нет модели»", () => {
    for (const reason of ["not_accepted", "not_ready"]) {
      const s = parsePlanSelection(sel(item([excluded("p-2", reason)], { outcome: "empty", chosen_product_id: null, choice_reason: null, empty_cause: "no_model" })));
      expect(s, reason).not.toBeNull();
      expect(planSelectionChosen(s!)).toEqual([]);
      expect(planSelectionSummary(s!)).toMatchObject({ chosen: 0, empty: 1, byCause: { no_model: 1 }, emptyRooms: ["living"] });
    }
  });

  it("неподходящие размеры: выбрана быть не может; пустой предмет — с причиной «размеры», а не «нет модели»", () => {
    for (const reason of ["size_mismatch", "placement_failed"]) {
      const s = parsePlanSelection(sel(item([excluded("p-2", reason)], { outcome: "empty", chosen_product_id: null, choice_reason: null, empty_cause: "size_mismatch" })));
      expect(s, reason).not.toBeNull();
      expect(planSelectionSummary(s!).byCause).toEqual({ size_mismatch: 1 });
    }
    // причину «размеры» нельзя выдать за другую: по кандидатам она одна
    expect(parsePlanSelection(sel(item([excluded("p-2", "size_mismatch")], { outcome: "empty", chosen_product_id: null, choice_reason: null, empty_cause: "no_model" })))).toBeNull();
  });

  it.each(NOT_IN_STOCK)("недоступный товар (наличие «%s»): выбранным и допущенным не бывает", (availability) => {
    expect(parsePlanSelection(sel(item([cand({ availability })])))).toBeNull();
    expect(parsePlanSelection(withTwo(cand(), cand({ product_id: "p-2", decision: "eligible", model_version: "v1", availability })))).toBeNull();
  });

  it("недоступный товар отклонён честно: «нет в наличии» — только при ответе сайта «нет»/«страницы нет», молчание — «неизвестно»; пустой предмет — «нет товара»", () => {
    const empty = (c: unknown) => sel(item([c], { outcome: "empty", chosen_product_id: null, choice_reason: null, empty_cause: "no_product" }));
    expect(parsePlanSelection(empty(excluded("p-2", "unavailable")))).not.toBeNull();
    expect(parsePlanSelection(empty(excluded("p-2", "availability_unknown")))).not.toBeNull();
    // молчание сайта нельзя записать как «нет в наличии», а «нет» — как «неизвестно»
    expect(parsePlanSelection(empty(cand({ product_id: "p-2", model_version: null, decision: "excluded", availability: "site_silent", reasons: ["unavailable"] })))).toBeNull();
    expect(parsePlanSelection(empty(cand({ product_id: "p-2", model_version: null, decision: "excluded", availability: "out_of_stock", reasons: ["availability_unknown"] })))).toBeNull();
    expect(parsePlanSelection(empty(cand({ product_id: "p-2", model_version: null, decision: "excluded", availability: "in_stock", reasons: ["unavailable"] })))).toBeNull();
  });

  it("выбранный обязан быть воспроизводимым: версия модели и размеры известны; неизвестный размер не выдают за «не подходит»", () => {
    expect(parsePlanSelection(sel(item([cand({ model_version: null })])))).toBeNull();
    expect(parsePlanSelection(sel(item([cand({ footprint_mm: null })])))).toBeNull();
    expect(parsePlanSelection(withTwo(cand(), cand({ product_id: "p-2", model_version: null, footprint_mm: null, decision: "excluded", reasons: ["size_mismatch"] })))).toBeNull();
  });

  it("запись, где отклонённый стоит выбранным (id не тот), не принимается: выбранный — ровно тот, что помечен", () => {
    expect(parsePlanSelection(withTwo(cand(), excluded("p-2", "not_accepted")))).not.toBeNull();
    expect(parsePlanSelection(sel(item([cand({ decision: "eligible", model_version: "v1" }), excluded("p-2", "not_accepted")], { chosen_product_id: "p-2" })))).toBeNull();
    expect(parsePlanSelection(sel(item([excluded("p-2", "not_accepted")], { chosen_product_id: "p-2" })))).toBeNull();
    // выбран p-1, а отметка указывает на отклонённого p-2 — не принимается
    expect(parsePlanSelection(sel(item([cand(), excluded("p-2", "not_accepted")], { chosen_product_id: "p-2" })))).toBeNull();
    // отклонённый без причины — читателю не объяснить, почему не взяли
    expect(parsePlanSelection(withTwo(cand(), cand({ product_id: "p-2", model_version: null, decision: "excluded", reasons: [] })))).toBeNull();
  });
  it("допущенный, но не выбранный, в список выбранных не попадает, даже если стоит в записи раньше выбранного", () => {
    const s = parsePlanSelection(sel(item([cand({ product_id: "p-2", decision: "eligible", model_version: "v1" }), cand()])));
    expect(s).not.toBeNull();
    expect(planSelectionChosen(s!)).toEqual([{ room_id: "living", role: "sofa", product_id: "p-1", model_version: "v3" }]);
  });
});

describe("замена снятого товара: тот же допуск, что у исходного", () => {
  const rcand = (over: Record<string, unknown> = {}) => ({ product_id: "p-9", model_version: "v2", availability: "in_stock", decision: "chosen", reasons: [], ...over });

  it("словарь причин подбора — часть словаря замены; словарь наличия тот же (одно слово — один смысл)", () => {
    expect([...PLAN_EXCLUSION_REASONS]).toEqual(["not_accepted", "not_ready", "unavailable", "availability_unknown", "other_region", "style_mismatch", "size_mismatch", "placement_failed"]);
    for (const r of PLAN_EXCLUSION_REASONS) expect(replacementExclusionReason.options).toContain(r);
    expect(replacementAvailability.options).toEqual(["in_stock", "out_of_stock", "page_gone", "site_silent", "unchecked"]);
    for (const r of PLAN_EXCLUSION_REASONS) expect(PLAN_EXCLUSION_STAGE[r]).toBeTruthy();
  });

  it("допуск замены нельзя ослабить: принятая, готовая, доступная — все три только «да»", () => {
    const base = { original_product_id: "p-1", region: "RU", room_id: "living", role: "sofa", footprint_mm: { width: 2000, depth: 900, height: 800 }, style: "scandinavian" };
    expect(replacementCriteria.safeParse({ ...base, require: { accepted: true, ready: true, available: true } }).success).toBe(true);
    for (const k of ["accepted", "ready", "available"]) {
      expect(replacementCriteria.safeParse({ ...base, require: { accepted: true, ready: true, available: true, [k]: false } }).success, k).toBe(false);
    }
  });

  it.each(PLAN_EXCLUSION_REASONS)("замена с причиной отказа «%s» выбранной не бывает — как и в подборе", (reason) => {
    expect(replacementCandidate.safeParse(rcand({ reasons: [reason] })).success).toBe(false);
  });

  it.each(NOT_IN_STOCK)("замена с наличием «%s» выбранной не бывает — как и в подборе", (availability) => {
    expect(replacementCandidate.safeParse(rcand({ availability })).success).toBe(false);
  });

  it("годная замена (в наличии, версия модели есть, причин нет) принимается — тот же допуск пропускает годное", () => {
    expect(replacementCandidate.safeParse(rcand()).success).toBe(true);
  });
});
