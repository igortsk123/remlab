import { describe, expect, it } from "vitest";
import {
  PLAN_CHOICE_REASONS, PLAN_CHOICE_REASON_LABEL, PLAN_EMPTY_CAUSES, PLAN_EMPTY_CAUSE_LABEL, PLAN_EXCLUSION_REASONS, PLAN_EXCLUSION_STAGE, PLAN_SELECTION_ROOMS_MAX,
  parsePlanSelection, planEmptyCauseOf, planSelectionChosen, planSelectionSummary,
} from "@/contracts/plan-selection";
import { replacementExclusionReason } from "@/contracts/product-replacement";

// №1012 (Z4081): запись подбора мебели по комнатам — версии каталога и правил, выбранная модель, размеры, наличие, причина выбора, причины пустоты. Чистые функции, без базы.
const fp = { width: 2000, depth: 900, height: 800 };
const cand = (over: Record<string, unknown> = {}) => ({ product_id: "p-1", model_version: "v3", availability: "in_stock", footprint_mm: fp, decision: "chosen", reasons: [], ...over });
const excl = (id: string, reasons: string[], over: Record<string, unknown> = {}) =>
  cand({ product_id: id, model_version: null, availability: "in_stock", footprint_mm: fp, decision: "excluded", reasons, ...over });
const chosenItem = (over: Record<string, unknown> = {}) => ({
  role: "sofa", outcome: "chosen", chosen_product_id: "p-1", choice_reason: "style_match", empty_cause: null, processing_failed: false,
  candidates: [cand(), cand({ product_id: "p-2", decision: "eligible", model_version: "v1" })], ...over,
});
const emptyItem = (role: string, cause: string, candidates: unknown[], over: Record<string, unknown> = {}) => ({
  role, outcome: "empty", chosen_product_id: null, choice_reason: null, empty_cause: cause, processing_failed: false, candidates, ...over,
});
const room = (id: string, items: unknown[], over: Record<string, unknown> = {}) => ({ room_id: id, style: "scandinavian", items, ...over });
const sel = (over: Record<string, unknown> = {}) => ({
  apartment_version: 3, catalog_version: "cat-2027-01-01", rules_version: "rules-12", decided_at: "2027-01-02T01:00:00+00:00",
  rooms: [room("living", [chosenItem()])], ...over,
});

describe("plan-selection: запись подбора", () => {
  it("верная запись читается как есть: версии каталога и правил, комната, стиль, модель, размеры, наличие, причина выбора", () => {
    const s = parsePlanSelection(sel())!;
    expect(s.catalog_version).toBe("cat-2027-01-01");
    expect(s.rules_version).toBe("rules-12");
    expect(s.apartment_version).toBe(3);
    const r = s.rooms[0]!;
    expect(r.room_id).toBe("living");
    expect(r.style).toBe("scandinavian");
    const it = r.items[0]!;
    expect(it.choice_reason).toBe("style_match");
    expect(it.candidates[0]).toMatchObject({ product_id: "p-1", model_version: "v3", availability: "in_stock", footprint_mm: fp, decision: "chosen" });
  });

  it("версии: номер версии квартиры с 1; версии каталога и правил — непустые; лишнее поле и неверное время — нет", () => {
    expect(parsePlanSelection(sel({ apartment_version: 0 }))).toBeNull();
    expect(parsePlanSelection(sel({ apartment_version: 1.5 }))).toBeNull();
    expect(parsePlanSelection(sel({ catalog_version: "" }))).toBeNull();
    expect(parsePlanSelection(sel({ rules_version: "" }))).toBeNull();
    expect(parsePlanSelection(sel({ decided_at: "вчера" }))).toBeNull();
    expect(parsePlanSelection(sel({ extra: 1 }))).toBeNull();
    expect(parsePlanSelection(null)).toBeNull();
  });

  it("комнаты: хотя бы одна, без повторов, не больше предела, id комнаты страницы; стиль — из словаря стилей", () => {
    expect(parsePlanSelection(sel({ rooms: [] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem()]), room("living", [chosenItem()])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("Living Room", [chosenItem()])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem()], { style: "baroque" })] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem()], { style: null })] }))).not.toBeNull();
    const many = (n: number) => Array.from({ length: n }, (_, i) => room(`r-${i}`, [chosenItem()]));
    expect(parsePlanSelection(sel({ rooms: many(PLAN_SELECTION_ROOMS_MAX + 1) }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: many(PLAN_SELECTION_ROOMS_MAX) }))).not.toBeNull();
  });

  it("предметы: в комнате хотя бы один, роль не повторяется", () => {
    expect(parsePlanSelection(sel({ rooms: [room("living", [])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem(), chosenItem()])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem(), chosenItem({ role: "table" })])] }))).not.toBeNull();
  });

  it("выбранный предмет: ровно один выбранный кандидат, совпадает с отметкой, причина выбора обязательна", () => {
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ candidates: [cand({ decision: "eligible", model_version: "v1" })] })])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ candidates: [cand(), cand({ product_id: "p-2" })] })])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ chosen_product_id: "p-2" })])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ chosen_product_id: null })])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ choice_reason: null })])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ choice_reason: "на глаз" })])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ empty_cause: "no_model" })])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ processing_failed: true })])] }))).toBeNull();
  });

  it("«единственный подходящий» — только когда допущенных кандидатов больше нет; есть ещё допущенный — нет", () => {
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ choice_reason: "only_suitable" })])] }))).toBeNull();
    expect(parsePlanSelection(sel({ rooms: [room("living", [chosenItem({ choice_reason: "only_suitable", candidates: [cand(), excl("p-2", ["size_mismatch"])] })])] }))).not.toBeNull();
  });

  it("выбранный кандидат: версия модели и размеры обязательны, в наличии; допущенный — тоже только в наличии", () => {
    const one = (c: unknown) => sel({ rooms: [room("living", [chosenItem({ candidates: [c] })])] });
    expect(parsePlanSelection(one(cand({ model_version: null })))).toBeNull();
    expect(parsePlanSelection(one(cand({ footprint_mm: null })))).toBeNull();
    expect(parsePlanSelection(one(cand({ availability: "site_silent" })))).toBeNull();
    expect(parsePlanSelection(one(cand({ availability: "out_of_stock" })))).toBeNull();
    const el = (c: unknown) => sel({ rooms: [room("living", [chosenItem({ candidates: [cand(), c] })])] });
    expect(parsePlanSelection(el(cand({ product_id: "p-2", decision: "eligible", availability: "unchecked" })))).toBeNull();
    expect(parsePlanSelection(el(cand({ product_id: "p-2", decision: "eligible" })))).not.toBeNull();
  });

  it("размеры: положительные целые мм, не больше 100 000; «не подходят размеры» без размеров — нет (неизвестный размер не «не подходит»)", () => {
    const one = (f: unknown) => sel({ rooms: [room("living", [chosenItem({ candidates: [cand({ footprint_mm: f })] })])] });
    expect(parsePlanSelection(one({ width: 0, depth: 900, height: 800 }))).toBeNull();
    expect(parsePlanSelection(one({ width: 2000.5, depth: 900, height: 800 }))).toBeNull();
    expect(parsePlanSelection(one({ width: 100_001, depth: 900, height: 800 }))).toBeNull();
    expect(parsePlanSelection(one({ width: 2000, depth: 900 }))).toBeNull();
    const mism = (footprint_mm: unknown) => sel({ rooms: [room("living", [chosenItem({ candidates: [cand(), excl("p-2", ["size_mismatch"], { footprint_mm })] })])] });
    expect(parsePlanSelection(mism(null))).toBeNull();
    expect(parsePlanSelection(mism(fp))).not.toBeNull();
  });

  it("кандидат: отклонённый — с причиной, причины только у отклонённого, без повторов; один товар дважды — нет", () => {
    const with_ = (...cs: unknown[]) => sel({ rooms: [room("living", [chosenItem({ candidates: [cand(), ...cs] })])] });
    expect(parsePlanSelection(with_(excl("p-2", [])))).toBeNull();
    expect(parsePlanSelection(with_(cand({ product_id: "p-2", decision: "eligible", reasons: ["not_ready"] })))).toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["not_ready", "not_ready"])))).toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["придумано"])))).toBeNull();
    expect(parsePlanSelection(with_(excl("p-1", ["not_ready"])))).toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["not_ready", "style_mismatch"])))).not.toBeNull();
  });

  it("молчание сайта ≠ «нет в наличии»: «нет товара» — только при ответе «нет»/«страницы нет»; «неизвестно» — только при молчании или непроверенном", () => {
    const with_ = (c: unknown) => sel({ rooms: [room("living", [chosenItem({ candidates: [cand(), c] })])] });
    expect(parsePlanSelection(with_(excl("p-2", ["unavailable"], { availability: "site_silent" })))).toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["unavailable"], { availability: "in_stock" })))).toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["unavailable"], { availability: "out_of_stock" })))).not.toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["unavailable"], { availability: "page_gone" })))).not.toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["availability_unknown"], { availability: "out_of_stock" })))).toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["availability_unknown"], { availability: "site_silent" })))).not.toBeNull();
    expect(parsePlanSelection(with_(excl("p-2", ["availability_unknown"], { availability: "unchecked" })))).not.toBeNull();
  });

  it("пустой предмет: нет выбранного, нет причины выбора, допущенного без сбоя быть не может", () => {
    const e = (over: Record<string, unknown>) => sel({ rooms: [room("living", [emptyItem("sofa", "no_model", [excl("p-2", ["not_ready"])], over)])] });
    expect(parsePlanSelection(e({}))).not.toBeNull();
    expect(parsePlanSelection(e({ chosen_product_id: "p-2" }))).toBeNull();
    expect(parsePlanSelection(e({ choice_reason: "manual_pick" }))).toBeNull();
    expect(parsePlanSelection(e({ candidates: [cand()] }))).toBeNull();
    expect(parsePlanSelection(e({ candidates: [cand({ decision: "eligible" })] }))).toBeNull();
    expect(parsePlanSelection(e({ empty_cause: null }))).toBeNull();
    // допущенный кандидат и «нет товара» (причина сходится с пустым списком отклонённых) — всё равно нет: без сбоя допущенный обязан быть выбран
    const eligibleOnly = (over: Record<string, unknown>) => sel({ rooms: [room('living', [emptyItem('sofa', 'no_product', [cand({ decision: 'eligible' })], over)])] });
    expect(parsePlanSelection(eligibleOnly({}))).toBeNull();
    expect(parsePlanSelection(eligibleOnly({ processing_failed: true, empty_cause: 'processing_error' }))).not.toBeNull();
  });

  it("причина пустоты выводится из кандидатов: нет модели / нет товара / стиль / размеры — по самой дальней стадии; ошибка обработки сильнее всего", () => {
    const cause = (candidates: { reasons: string[] }[], processing_failed = false) => planEmptyCauseOf({ processing_failed, candidates: candidates as never });
    expect(cause([])).toBe("no_product");
    expect(cause([{ reasons: ["not_accepted"] }])).toBe("no_model");
    expect(cause([{ reasons: ["not_ready"] }])).toBe("no_model");
    expect(cause([{ reasons: ["unavailable"] }])).toBe("no_product");
    expect(cause([{ reasons: ["availability_unknown"] }])).toBe("no_product");
    expect(cause([{ reasons: ["other_region"] }])).toBe("no_product");
    expect(cause([{ reasons: ["style_mismatch"] }])).toBe("style_mismatch");
    expect(cause([{ reasons: ["size_mismatch"] }])).toBe("size_mismatch");
    expect(cause([{ reasons: ["placement_failed"] }])).toBe("size_mismatch");
    // несколько кандидатов: берётся самая дальняя стадия из тех, что кто-то прошёл
    expect(cause([{ reasons: ["not_ready"] }, { reasons: ["unavailable"] }])).toBe("no_product");
    expect(cause([{ reasons: ["not_ready"] }, { reasons: ["unavailable"] }, { reasons: ["size_mismatch"] }])).toBe("size_mismatch");
    expect(cause([{ reasons: ["style_mismatch"] }, { reasons: ["not_accepted"] }])).toBe("style_mismatch");
    // кандидат «ломается» на самой ранней стадии: модель не готова, размеры тоже не те — это «нет модели», а не «размеры»
    expect(cause([{ reasons: ["size_mismatch", "not_ready"] }])).toBe("no_model");
    expect(cause([{ reasons: ["unavailable"] }, { reasons: ["size_mismatch", "unavailable"] }])).toBe("no_product");
    expect(cause([{ reasons: ["size_mismatch"] }], true)).toBe("processing_error");
    expect(cause([], true)).toBe("processing_error");
  });

  it("запись с причиной пустоты, не сходящейся с кандидатами, — нет; с ошибкой обработки — причина «ошибка обработки»", () => {
    const e = (cause: string, candidates: unknown[], over: Record<string, unknown> = {}) => sel({ rooms: [room("living", [emptyItem("sofa", cause, candidates, over)])] });
    expect(parsePlanSelection(e("no_product", [excl("p-2", ["size_mismatch"])]))).toBeNull();
    expect(parsePlanSelection(e("size_mismatch", [excl("p-2", ["size_mismatch"])]))).not.toBeNull();
    expect(parsePlanSelection(e("no_product", []))).not.toBeNull();
    expect(parsePlanSelection(e("no_model", []))).toBeNull();
    expect(parsePlanSelection(e("processing_error", [excl("p-2", ["size_mismatch"])], { processing_failed: true }))).not.toBeNull();
    expect(parsePlanSelection(e("size_mismatch", [excl("p-2", ["size_mismatch"])], { processing_failed: true }))).toBeNull();
    // при сбое допущенный кандидат возможен: предмет не оценили до конца
    expect(parsePlanSelection(e("processing_error", [cand({ decision: "eligible" })], { processing_failed: true }))).not.toBeNull();
  });

  it("словари: у каждой причины и каждой причины пустоты есть подпись; причины подбора — часть словаря замены; каждая причина привязана к стадии", () => {
    for (const c of PLAN_EMPTY_CAUSES) expect(PLAN_EMPTY_CAUSE_LABEL[c].length).toBeGreaterThan(3);
    for (const c of PLAN_CHOICE_REASONS) expect(PLAN_CHOICE_REASON_LABEL[c].length).toBeGreaterThan(3);
    for (const r of PLAN_EXCLUSION_REASONS) {
      expect(replacementExclusionReason.options).toContain(r);
      expect(["model", "product", "style", "size"]).toContain(PLAN_EXCLUSION_STAGE[r]);
    }
    expect([...PLAN_EMPTY_CAUSES]).toEqual(["no_model", "no_product", "style_mismatch", "size_mismatch", "processing_error"]);
  });

  it("сводка: сколько выбрано, сколько пусто и почему, какие комнаты остались совсем пустыми", () => {
    const s = parsePlanSelection(sel({
      rooms: [
        room("living", [chosenItem(), emptyItem("table", "size_mismatch", [excl("p-5", ["size_mismatch"])])]),
        room("bedroom", [emptyItem("bed", "no_model", [excl("p-6", ["not_ready"])]), emptyItem("wardrobe", "no_product", [])]),
        room("kids", [emptyItem("bed", "processing_error", [], { processing_failed: true }), emptyItem("desk", "no_model", [excl("p-7", ["not_accepted"])])]),
      ],
    }))!;
    expect(planSelectionSummary(s)).toEqual({
      rooms: 3, items: 6, chosen: 1, empty: 5,
      byCause: { size_mismatch: 1, no_model: 2, no_product: 1, processing_error: 1 },
      emptyRooms: ["bedroom", "kids"],
    });
  });

  it("сводка полностью выбранной квартиры: пустых нет, причин нет, пустых комнат нет", () => {
    const s = parsePlanSelection(sel({ rooms: [room("living", [chosenItem()]), room("bedroom", [chosenItem({ role: "bed" })])] }))!;
    expect(planSelectionSummary(s)).toEqual({ rooms: 2, items: 2, chosen: 2, empty: 0, byCause: {}, emptyRooms: [] });
  });

  it("что выбрано (для воспроизведения): комната, роль, товар и версия модели, в порядке записи; пустые предметы не входят", () => {
    const s = parsePlanSelection(sel({
      rooms: [
        room("living", [chosenItem({ candidates: [cand({ product_id: "p-2", decision: "eligible", model_version: "v1" }), cand()] }), emptyItem("table", "processing_error", [cand({ product_id: "p-8", decision: "eligible" })], { processing_failed: true })]),
        room("bedroom", [chosenItem({ role: "bed", chosen_product_id: "p-9", candidates: [cand({ product_id: "p-9", model_version: "v7" })] })]),
      ],
    }))!;
    expect(planSelectionChosen(s)).toEqual([
      { room_id: "living", role: "sofa", product_id: "p-1", model_version: "v3" },
      { room_id: "bedroom", role: "bed", product_id: "p-9", model_version: "v7" },
    ]);
  });
});
