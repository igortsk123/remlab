import { describe, expect, it } from "vitest";
import { parsePlanSelection, planSelection, planSelectionChosen, planSelectionSummary } from "@/contracts/plan-selection";

// Z4539 (доделка к Z4081 и Z4169, план Астры №1012/№1018): поломка «О» выжила — предмет помечен ПУСТЫМ, а среди кандидатов есть выбранный. Что делает код (contracts/plan-selection.ts, planItem):
//   такая запись ОТКЛОНЯЕТСЯ — проверка «предмет пуст, а среди кандидатов есть выбранный» (путь candidates). Это не дыра: пустой предмет с выбранным кандидатом в запись не попадает.
// Второй слой (на случай записи, собранной мимо разбора): счёт и список выбранных идут по `outcome`, а не по отметке кандидата — пустой предмет выбранным не считается.
// Тест фиксирует текущее поведение; контракт не менялся. Значения и имена — из contracts/plan-selection.ts; база и сеть не нужны.

const fp = { width: 2000, depth: 900, height: 800 };
const cand = (over: Record<string, unknown> = {}) => ({ product_id: "p-1", model_version: "v3", availability: "in_stock", footprint_mm: fp, decision: "chosen", reasons: [], ...over });
const excluded = (id: string, reason: string, over: Record<string, unknown> = {}) =>
  cand({ product_id: id, model_version: null, availability: "in_stock", decision: "excluded", reasons: [reason], ...over });
/** Пустой предмет: по умолчанию причина сходится с кандидатами (ни у кого нет причин — «нет товара»), чтобы единственная претензия была к выбранному кандидату. */
const emptyItem = (candidates: unknown[], over: Record<string, unknown> = {}) => ({
  role: "sofa", outcome: "empty", chosen_product_id: null, choice_reason: null, empty_cause: "no_product", processing_failed: false, candidates, ...over,
});
const sel = (...items: unknown[]) => ({
  apartment_version: 2, catalog_version: "cat-1", rules_version: "rules-1", decided_at: "2027-01-02T10:00:00+00:00",
  rooms: [{ room_id: "living", style: "scandinavian", items }],
});
const ITEM_PATH = ["rooms", 0, "items", 0];
const issuesOf = (x: unknown) => {
  const r = planSelection.safeParse(x);
  return r.success ? null : r.error.issues.map((i) => ({ path: i.path.join("."), message: i.message }));
};
const CHOSEN_MSG = "предмет пуст, а среди кандидатов есть выбранный";

describe("пустой предмет при выбранном кандидате — запись отклоняется", () => {
  it("контроль: пустой предмет без выбранных кандидатов принимается (иначе отказы ниже могли быть случайными)", () => {
    expect(parsePlanSelection(sel(emptyItem([])))).not.toBeNull();
    expect(parsePlanSelection(sel(emptyItem([excluded("p-2", "not_accepted")], { empty_cause: "no_model" })))).not.toBeNull();
  });

  it("пустой предмет и единственный кандидат помечен выбранным — отказ именно по этому правилу (одна претензия, путь candidates)", () => {
    const x = sel(emptyItem([cand()]));
    expect(parsePlanSelection(x)).toBeNull();
    expect(issuesOf(x)).toEqual([{ path: [...ITEM_PATH, "candidates"].join("."), message: expect.stringContaining(CHOSEN_MSG) }]);
  });

  it("выбранный кандидат рядом с отклонённым: причина пустоты честно сходится с отклонённым (размеры), но запись всё равно отклоняется по выбранному", () => {
    const x = sel(emptyItem([cand(), excluded("p-2", "size_mismatch", { footprint_mm: fp })], { empty_cause: "size_mismatch" }));
    expect(parsePlanSelection(x)).toBeNull();
    expect(issuesOf(x)).toEqual([{ path: [...ITEM_PATH, "candidates"].join("."), message: expect.stringContaining(CHOSEN_MSG) }]);
  });

  it("сбой обработки не оправдывает выбранного кандидата у пустого предмета (причина — «ошибка обработки», выбранный всё равно лишний)", () => {
    const x = sel(emptyItem([cand()], { processing_failed: true, empty_cause: "processing_error" }));
    expect(parsePlanSelection(x)).toBeNull();
    expect(issuesOf(x)).toEqual([{ path: [...ITEM_PATH, "candidates"].join("."), message: expect.stringContaining(CHOSEN_MSG) }]);
  });

  it("правило не зависит от соседей: пустой предмет с выбранным кандидатом ломает запись целиком, даже если другие предметы и комнаты верны", () => {
    const good = { role: "bed", outcome: "chosen", chosen_product_id: "p-7", choice_reason: "only_suitable", empty_cause: null, processing_failed: false, candidates: [cand({ product_id: "p-7" })] };
    const x = sel(good, emptyItem([cand()]));
    expect(parsePlanSelection(x)).toBeNull();
    expect(issuesOf(x)).toEqual([{ path: ["rooms", 0, "items", 1, "candidates"].join("."), message: expect.stringContaining(CHOSEN_MSG) }]);
    expect(parsePlanSelection(sel(good))).not.toBeNull();
  });

  it("два выбранных кандидата у пустого предмета — тоже отказ (не «больше одного»: хватает одного)", () => {
    const x = sel(emptyItem([cand(), cand({ product_id: "p-2" })]));
    expect(parsePlanSelection(x)).toBeNull();
    expect(issuesOf(x)!.map((i) => i.message)).toContain(CHOSEN_MSG);
  });
});

describe("пустой предмет: отметки выбора не бывает (соседние правила той же ветки)", () => {
  it("пустой предмет с отметкой выбранного товара — отказ по полю chosen_product_id", () => {
    const x = sel(emptyItem([excluded("p-2", "not_accepted")], { empty_cause: "no_model", chosen_product_id: "p-2" }));
    expect(parsePlanSelection(x)).toBeNull();
    expect(issuesOf(x)).toEqual([{ path: [...ITEM_PATH, "chosen_product_id"].join("."), message: expect.stringContaining("предмет пуст ⇒ выбранного товара нет") }]);
  });

  it("пустой предмет с причиной выбора — отказ по полю choice_reason", () => {
    const x = sel(emptyItem([excluded("p-2", "not_accepted")], { empty_cause: "no_model", choice_reason: "style_match" }));
    expect(parsePlanSelection(x)).toBeNull();
    expect(issuesOf(x)).toEqual([{ path: [...ITEM_PATH, "choice_reason"].join("."), message: expect.stringContaining("у пустого предмета причины выбора нет") }]);
  });

  it("всё сразу: выбранный кандидат, отметка и причина выбора у пустого предмета — три отдельных претензии, ни одна не глушит другие", () => {
    const x = sel(emptyItem([cand()], { chosen_product_id: "p-1", choice_reason: "style_match" }));
    expect(issuesOf(x)!.map((i) => i.path).sort()).toEqual([
      [...ITEM_PATH, "candidates"].join("."), [...ITEM_PATH, "choice_reason"].join("."), [...ITEM_PATH, "chosen_product_id"].join("."),
    ]);
  });
});

describe("второй слой: счёт и список выбранных идут по итогу предмета, а не по отметке кандидата", () => {
  // Запись, собранная мимо разбора (в обход parsePlanSelection): пустой предмет, у кандидата отметка «выбран». Читатель записи выбранным его не считает.
  const raw = { rooms: [{ room_id: "living", style: "scandinavian", items: [emptyItem([cand()])] }] } as unknown as Parameters<typeof planSelectionChosen>[0];

  it("в список выбранных (для воспроизведения подбора) пустой предмет не попадает, хотя кандидат помечен «выбран»", () => {
    expect(planSelectionChosen(raw)).toEqual([]);
  });

  it("в сводке он — пустой: выбрано 0, пусто 1, причина «нет товара», комната осталась пустой", () => {
    expect(planSelectionSummary(raw)).toEqual({ rooms: 1, items: 1, chosen: 0, empty: 1, byCause: { no_product: 1 }, emptyRooms: ["living"] });
  });

  it("контраст: тот же кандидат у предмета с итогом «выбран» и верной записью — попадает и в список, и в счёт", () => {
    const ok = parsePlanSelection(sel({ role: "sofa", outcome: "chosen", chosen_product_id: "p-1", choice_reason: "only_suitable", empty_cause: null, processing_failed: false, candidates: [cand()] }));
    expect(ok).not.toBeNull();
    expect(planSelectionChosen(ok!)).toEqual([{ room_id: "living", role: "sofa", product_id: "p-1", model_version: "v3" }]);
    expect(planSelectionSummary(ok!)).toMatchObject({ chosen: 1, empty: 0, emptyRooms: [] });
  });
});
