import { describe, expect, it } from "vitest";
import { PLAN_CHOICE_REASONS, PLAN_CHOICE_REASON_LABEL, PLAN_EMPTY_CAUSES, PLAN_EMPTY_CAUSE_LABEL, PLAN_EXCLUSION_REASONS, PLAN_EXCLUSION_STAGE, parsePlanSelection } from "@/contracts/plan-selection";
import {
  PLAN_EMPTY_CAUSE_OWNER,
  PLAN_EXCLUSION_REASON_LABEL,
  buildPlanRoomView,
  planFootprintText,
  planRoomViewById,
  readPlanSelectionView,
  type PlanSelectionView,
} from "@/lib/admin/plan-selection";

// №1017 (Z4168): по комнате видно выбранные модели и причины исключения неподходящих. Чистые функции, без базы; вход — запись подбора №1012.
const fp = { width: 2000, depth: 900, height: 800 };
const cand = (over: Record<string, unknown> = {}) => ({ product_id: "p-1", model_version: "v3", availability: "in_stock", footprint_mm: fp, decision: "chosen", reasons: [], ...over });
const excl = (id: string, reasons: string[], over: Record<string, unknown> = {}) =>
  cand({ product_id: id, model_version: null, availability: "in_stock", footprint_mm: fp, decision: "excluded", reasons, ...over });
const emptyItem = (role: string, cause: string, candidates: unknown[], over: Record<string, unknown> = {}) => ({
  role, outcome: "empty", chosen_product_id: null, choice_reason: null, empty_cause: cause, processing_failed: false, candidates, ...over,
});
const sofa = {
  role: "sofa", outcome: "chosen", chosen_product_id: "p-1", choice_reason: "style_match", empty_cause: null, processing_failed: false,
  candidates: [
    cand(),
    cand({ product_id: "p-2", decision: "eligible", model_version: "v1" }),
    // размеры раньше в записи, чем стиль: показ обязан выстроить причины по стадиям (стиль → размеры)
    excl("p-3", ["size_mismatch", "style_mismatch"], { footprint_mm: { width: 3000, depth: 1200, height: 900 } }),
    excl("p-4", ["not_accepted"]),
  ],
};
const table = emptyItem("table", "no_product", [excl("p-5", ["unavailable"], { availability: "out_of_stock" })]);
const bed = emptyItem("bed", "no_model", [excl("p-6", ["not_ready"])]);
const wardrobe = emptyItem("wardrobe", "processing_error", [], { processing_failed: true });
const room = (id: string, items: unknown[], style: string | null = "scandinavian") => ({ room_id: id, style, items });
const sel = (over: Record<string, unknown> = {}) => ({
  apartment_version: 3, catalog_version: "cat-2027-01-01", rules_version: "rules-12", decided_at: "2027-01-02T01:00:00+00:00",
  rooms: [room("living", [sofa, table]), room("bedroom", [bed, wardrobe])], ...over,
});
const view = (over: Record<string, unknown> = {}): PlanSelectionView => {
  const r = readPlanSelectionView(sel(over));
  if (!r.ok) throw new Error("пример должен быть верной записью");
  return r.view;
};

describe("plan-selection (вид): выбранные модели по комнате", () => {
  it("выбранный предмет: товар, версия модели, размеры, наличие и причина выбора словами", () => {
    const it = planRoomViewById(view(), "living")!.items[0]!;
    expect(it.outcome).toBe("chosen");
    expect(it.choice).toEqual({
      productId: "p-1", modelVersion: "v3", availability: "in_stock", footprint: fp, footprintText: "2000 × 900 × 800 мм",
      reason: "style_match", reasonLabel: "Лучше подошёл по стилю",
    });
    expect(it.empty).toBeNull();
  });

  it("причина выбора берётся из записи, а не «по умолчанию»: у каждой из четырёх — свои слова", () => {
    for (const reason of PLAN_CHOICE_REASONS) {
      // «единственный подходящий» допустим, только когда других допущенных нет
      const only = { ...sofa, choice_reason: reason, candidates: [cand(), ...(reason === "only_suitable" ? [] : [cand({ product_id: "p-2", decision: "eligible", model_version: "v1" })])] };
      const it = planRoomViewById(view({ rooms: [room("living", [only])] }), "living")!.items[0]!;
      expect(it.choice!.reason).toBe(reason);
      expect(it.choice!.reasonLabel).toBe(PLAN_CHOICE_REASON_LABEL[reason]);
    }
    expect(new Set(PLAN_CHOICE_REASONS.map((r) => PLAN_CHOICE_REASON_LABEL[r])).size).toBe(PLAN_CHOICE_REASONS.length);
  });

  it("допущенные, но не выбранные — отдельным списком и не смешиваются с отклонёнными", () => {
    const it = planRoomViewById(view(), "living")!.items[0]!;
    expect(it.alsoEligible).toEqual(["p-2"]);
    expect(it.excluded.map((e) => e.productId)).toEqual(["p-3", "p-4"]);
  });

  it("версии каталога, правил и квартиры — в виде, чтобы подбор можно было объяснить задним числом", () => {
    const v = view();
    expect([v.apartmentVersion, v.catalogVersion, v.rulesVersion, v.decidedAt]).toEqual([3, "cat-2027-01-01", "rules-12", "2027-01-02T01:00:00+00:00"]);
  });
});

describe("plan-selection (вид): причины исключения неподходящих", () => {
  it("у отклонённого видны причины словами, по порядку стадий допуска (стиль раньше размеров), со стадией", () => {
    const ex = planRoomViewById(view(), "living")!.items[0]!.excluded[0]!;
    expect(ex.productId).toBe("p-3");
    expect(ex.reasons).toEqual([
      { code: "style_mismatch", label: "Не подошёл стиль", stage: "style" },
      { code: "size_mismatch", label: "Не подошли размеры", stage: "size" },
    ]);
    expect(ex.footprintText).toBe("3000 × 1200 × 900 мм");
  });

  it("у отклонённого без размеров текст размеров пуст, а не «undefined»", () => {
    const it = { ...sofa, candidates: [cand(), excl("p-7", ["not_accepted"], { footprint_mm: null })] };
    const ex = planRoomViewById(view({ rooms: [room("living", [it])] }), "living")!.items[0]!.excluded[0]!;
    expect(ex.footprintText).toBeNull();
    expect(ex.reasons.map((r) => r.code)).toEqual(["not_accepted"]);
  });

  it("слова есть для каждой причины контракта, они разные и не пустые; стадия причины — из контракта", () => {
    const words = PLAN_EXCLUSION_REASONS.map((r) => PLAN_EXCLUSION_REASON_LABEL[r]);
    expect(words.every((w) => w.trim().length > 0)).toBe(true);
    expect(new Set(words).size).toBe(PLAN_EXCLUSION_REASONS.length);
    const ex = planRoomViewById(view(), "living")!.items[0]!.excluded;
    expect(ex.flatMap((e) => e.reasons).every((r) => r.stage === PLAN_EXCLUSION_STAGE[r.code] && r.label === PLAN_EXCLUSION_REASON_LABEL[r.code])).toBe(true);
  });

  it("сколько кандидатов комнаты отклонено по каждой причине: кандидат с двумя причинами — в обеих, нулевых нет", () => {
    expect(planRoomViewById(view(), "living")!.excludedByReason).toEqual({ style_mismatch: 1, size_mismatch: 1, not_accepted: 1, unavailable: 1 });
    expect(planRoomViewById(view(), "bedroom")!.excludedByReason).toEqual({ not_ready: 1 });
  });
});

describe("plan-selection (вид): пустые предметы и комнаты", () => {
  it("пустой предмет: причина словами и кому передать исправление (№2 модели, №7 товары, №5 подбор, разработка)", () => {
    const tbl = planRoomViewById(view(), "living")!.items[1]!;
    expect(tbl.outcome).toBe("empty");
    expect(tbl.choice).toBeNull();
    expect(tbl.empty).toEqual({ cause: "no_product", label: "Нет товара в наличии", owner: "Направление №7 (товары)", processingFailed: false });
    const [bed2, wardrobe2] = planRoomViewById(view(), "bedroom")!.items;
    expect(bed2!.empty).toMatchObject({ cause: "no_model", owner: "Направление №2 (3D-модели)" });
    expect(wardrobe2!.empty).toEqual({ cause: "processing_error", label: "Ошибка обработки", owner: "Разработка", processingFailed: true });
  });

  it("владелец исправления назван для каждой причины пустоты, слова — из контракта", () => {
    for (const c of PLAN_EMPTY_CAUSES) expect(PLAN_EMPTY_CAUSE_OWNER[c].length).toBeGreaterThan(0);
    expect(PLAN_EMPTY_CAUSE_OWNER.style_mismatch).toBe("Направление №5 (подбор)");
    expect(PLAN_EMPTY_CAUSE_OWNER.size_mismatch).toBe("Направление №5 (подбор)");
    const wardrobe2 = planRoomViewById(view(), "bedroom")!.items[1]!;
    expect(wardrobe2.empty!.label).toBe(PLAN_EMPTY_CAUSE_LABEL.processing_error);
  });

  it("пустая комната — где не выбран ни один предмет; комната с одним выбранным пустой не считается", () => {
    const living = planRoomViewById(view(), "living")!;
    const bedroom = planRoomViewById(view(), "bedroom")!;
    expect([living.chosen, living.empty, living.isEmptyRoom]).toEqual([1, 1, false]);
    expect([bedroom.chosen, bedroom.empty, bedroom.isEmptyRoom]).toEqual([0, 2, true]);
    expect(bedroom.emptyByCause).toEqual({ no_model: 1, processing_error: 1 });
    expect(living.emptyByCause).toEqual({ no_product: 1 });
  });

  it("счёт по причинам складывается: два предмета с одной причиной — 2, две отклонённые по одной причине — 2", () => {
    const b2 = emptyItem("bed2", "no_model", [excl("p-8", ["not_ready"]), excl("p-9", ["not_ready"])]);
    const r = planRoomViewById(view({ rooms: [room("bedroom", [bed, b2])] }), "bedroom")!;
    expect(r.emptyByCause).toEqual({ no_model: 2 });
    expect(r.excludedByReason).toEqual({ not_ready: 3 });
    expect([r.chosen, r.empty, r.isEmptyRoom]).toEqual([0, 2, true]);
  });

  it("сводка по всему подбору сходится с комнатами", () => {
    const v = view();
    expect(v.summary).toMatchObject({ rooms: 2, items: 4, chosen: 1, empty: 3, emptyRooms: ["bedroom"] });
    expect(v.rooms.reduce((n, r) => n + r.chosen, 0)).toBe(v.summary.chosen);
    expect(v.rooms.reduce((n, r) => n + r.empty, 0)).toBe(v.summary.empty);
  });
});

describe("plan-selection (вид): выбор комнаты и негодный вход", () => {
  it("по номеру комнаты — именно она, в порядке записи; такой комнаты нет — null, а не первая попавшаяся", () => {
    const v = view();
    expect(v.rooms.map((r) => r.roomId)).toEqual(["living", "bedroom"]);
    expect(planRoomViewById(v, "bedroom")!.roomId).toBe("bedroom");
    expect(planRoomViewById(v, "bedroom")!.style).toBe("scandinavian");
    expect(planRoomViewById(v, "kitchen")).toBeNull();
  });

  it("негодная запись — отказ, а не «дочищенный» вид: нет причины у отклонённого, лишнее поле, не объект, пустая комната без предметов", () => {
    const noReason = { ...sofa, candidates: [cand(), excl("p-9", [])] };
    for (const bad of [sel({ rooms: [room("living", [noReason])] }), { ...sel(), lishnee: 1 }, null, "text", 5, sel({ rooms: [] }), sel({ rooms: [room("living", [])] })]) {
      expect(readPlanSelectionView(bad)).toEqual({ ok: false, reason: "invalid" });
    }
  });

  it("запись не меняется при показе; вид одной комнаты строится и отдельно от всей записи", () => {
    const s = sel();
    const before = JSON.stringify(s);
    readPlanSelectionView(s);
    expect(JSON.stringify(s)).toBe(before);
    const v = view();
    const parsed = parsePlanSelection(s)!;
    expect(buildPlanRoomView(parsed.rooms[1]!)).toEqual(planRoomViewById(v, "bedroom"));
    expect(v.rooms[0]).toEqual(planRoomViewById(v, "living"));
  });

  it("размеры — ширина × глубина × высота", () => {
    expect(planFootprintText({ width: 1, depth: 2, height: 3 })).toBe("1 × 2 × 3 мм");
  });
});
