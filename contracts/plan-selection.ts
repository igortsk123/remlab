// Запись подбора мебели по комнатам квартиры (план Астры №1012, раздел «Связь с конвейером», «От планировки до готовой квартиры», задача Z4081).
// Что записано: версия каталога и правил, версия квартиры; по каждой комнате — стиль; по каждому предмету (роли) — кого взяли, какая версия модели, размеры, наличие, ПРИЧИНА выбора;
// а если предмет не встал — чем именно («нет модели», «нет товара», «не подходят размеры», «не подошёл стиль», «ошибка обработки»). Зачем: после ночного обновления каталога можно
// объяснить, почему вчера квартира была обставлена иначе, и направить исправление нужному исполнителю.
// Кто что делает: решение принимает подбор (№5 /try) по данным №7 (товары, наличие, размеры) и №2 (модели, стили); кабинет только ПОКАЗЫВАЕТ запись и не пересчитывает подбор.
// Допуск одинаков с заменой снятого товара (`contracts/product-replacement.ts`, №1052): принятая владельцем, готовая, доступная модель; словарь причин и наличия — оттуда же
// (один ответственный на слово; разошлись — не соберётся). Наличие: молчание сайта ≠ «нет в наличии» (`contracts/catalog-availability.ts`).
// Чистые данные и функции: без базы, сети, времени и денег (подбор и замена планировку не списывают — поправка владельца TG 2000). Где запись хранится — другие задачи (№1017, №1018).

import { z } from "zod";
import { trialPageRoomId } from "@/contracts/trial";
import { styleId } from "@/contracts/style";
import { replacementAvailability, type ReplacementExclusionReason } from "@/contracts/product-replacement";

const productId = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);
const mm = z.number().int().positive().max(100_000);

/** Пределы: квартира — единицы комнат и десятки предметов, но запись не должна расти без границы. */
export const PLAN_SELECTION_ROOMS_MAX = 200;
export const PLAN_SELECTION_ITEMS_MAX = 100;
export const PLAN_SELECTION_CANDIDATES_MAX = 500;

/** Почему кандидата НЕ взяли. Подмножество словаря замены (`replacementExclusionReason`): здесь нет «это сам снятый товар» и «такой уже стоит». */
export const PLAN_EXCLUSION_REASONS = [
  "not_accepted",
  "not_ready",
  "unavailable",
  "availability_unknown",
  "other_region",
  "style_mismatch",
  "size_mismatch",
  "placement_failed",
] as const;
export const planExclusionReason = z.enum(PLAN_EXCLUSION_REASONS);
export type PlanExclusionReason = z.infer<typeof planExclusionReason>;
// Сверка с источником на этапе типов: каждая причина подбора обязана быть в словаре замены.
const _reasonInReplacement: (r: PlanExclusionReason) => ReplacementExclusionReason = (r) => r;
void _reasonInReplacement;

/** Стадии допуска по порядку, как их проходит кандидат: модель → товар → стиль → размеры. */
export const PLAN_SELECTION_STAGES = ["model", "product", "style", "size"] as const;
export type PlanSelectionStage = (typeof PLAN_SELECTION_STAGES)[number];

/** На какой стадии «ломается» кандидат с этой причиной. */
export const PLAN_EXCLUSION_STAGE: Readonly<Record<PlanExclusionReason, PlanSelectionStage>> = {
  not_accepted: "model",
  not_ready: "model",
  unavailable: "product",
  availability_unknown: "product",
  other_region: "product",
  style_mismatch: "style",
  size_mismatch: "size",
  placement_failed: "size",
};

/** Почему предмет остался пустым — отдельные причины, чтобы направить исправление нужному исполнителю (№2 модели, №7 товары, №5 подбор, разработка). */
export const PLAN_EMPTY_CAUSES = ["no_model", "no_product", "style_mismatch", "size_mismatch", "processing_error"] as const;
export const planEmptyCause = z.enum(PLAN_EMPTY_CAUSES);
export type PlanEmptyCause = z.infer<typeof planEmptyCause>;

/** Что видит человек: коротко и простыми словами. */
export const PLAN_EMPTY_CAUSE_LABEL: Readonly<Record<PlanEmptyCause, string>> = {
  no_model: "Нет принятой готовой модели",
  no_product: "Нет товара в наличии",
  style_mismatch: "Не подошёл стиль",
  size_mismatch: "Не подошли размеры",
  processing_error: "Ошибка обработки",
};

const STAGE_CAUSE: Readonly<Record<PlanSelectionStage, PlanEmptyCause>> = {
  model: "no_model",
  product: "no_product",
  style: "style_mismatch",
  size: "size_mismatch",
};

/** Причина выбора выбранного товара. Закрытый список: новая причина — правка контракта.
 *  `style_match` — лучше подошёл по стилю; `only_suitable` — единственный, прошедший допуск; `kept_from_previous` — оставлен как в прошлой версии квартиры; `manual_pick` — выбрал сотрудник. */
export const PLAN_CHOICE_REASONS = ["style_match", "only_suitable", "kept_from_previous", "manual_pick"] as const;
export const planChoiceReason = z.enum(PLAN_CHOICE_REASONS);
export type PlanChoiceReason = z.infer<typeof planChoiceReason>;

export const PLAN_CHOICE_REASON_LABEL: Readonly<Record<PlanChoiceReason, string>> = {
  style_match: "Лучше подошёл по стилю",
  only_suitable: "Единственный подходящий",
  kept_from_previous: "Оставлен как в прошлой версии",
  manual_pick: "Выбран сотрудником",
};

const footprint = z.object({ width: mm, depth: mm, height: mm }).strict();

/** Один кандидат на предмет: взят (`chosen`), прошёл допуск, но не выбран (`eligible`), или отклонён (`excluded`, причины обязательны). */
export const planCandidate = z
  .object({
    product_id: productId,
    model_version: z.string().min(1).max(64).nullable(),
    availability: replacementAvailability,
    footprint_mm: footprint.nullable(),
    decision: z.enum(["chosen", "eligible", "excluded"]),
    reasons: z.array(planExclusionReason).max(PLAN_EXCLUSION_REASONS.length),
  })
  .strict()
  .superRefine((c, ctx) => {
    const bad = (message: string, path: string) => ctx.addIssue({ code: "custom", message, path: [path] });
    if (c.decision === "excluded" && c.reasons.length === 0) bad("отклонённый кандидат без причины: читатель не поймёт, почему", "reasons");
    if (c.decision !== "excluded" && c.reasons.length > 0) bad("причины исключения бывают только у отклонённого", "reasons");
    if (new Set(c.reasons).size !== c.reasons.length) bad("одна причина дважды", "reasons");
    if (c.decision !== "excluded" && c.availability !== "in_stock") bad("взять или допустить можно только товар «в наличии» по странице", "availability");
    if (c.decision === "chosen" && c.model_version === null) bad("выбранный товар без версии модели: воспроизвести подбор нечем", "model_version");
    if (c.decision === "chosen" && c.footprint_mm === null) bad("выбранный товар без размеров: расстановку нечем объяснить", "footprint_mm");
    // Молчание сайта ≠ «нет в наличии»: причина «нет товара» должна совпадать с тем, что известно о наличии.
    if (c.reasons.includes("unavailable") && c.availability !== "out_of_stock" && c.availability !== "page_gone") bad("«нет в наличии» — только когда сайт так ответил или страницы нет", "reasons");
    if (c.reasons.includes("availability_unknown") && c.availability !== "site_silent" && c.availability !== "unchecked") bad("«наличие неизвестно» — только когда сайт молчит или не проверяли", "reasons");
    if (c.reasons.includes("size_mismatch") && c.footprint_mm === null) bad("«не подходят размеры» без размеров: неизвестный размер — не «не подходит»", "footprint_mm");
  });
export type PlanCandidate = z.infer<typeof planCandidate>;

/** Причина пустого предмета по кандидатам. Правило: ошибка обработки сильнее всего (предмет не оценили); нет ни одного кандидата — нет товара;
 *  иначе — самая дальняя стадия, до которой дошёл хоть один кандидат (кандидат «ломается» на самой ранней своей стадии): так видно, что ближе всего к исправлению. */
export function planEmptyCauseOf(item: { processing_failed: boolean; candidates: readonly Pick<PlanCandidate, "reasons">[] }): PlanEmptyCause {
  if (item.processing_failed) return "processing_error";
  let furthest = -1;
  for (const c of item.candidates) {
    if (c.reasons.length === 0) continue;
    const first = Math.min(...c.reasons.map((r) => PLAN_SELECTION_STAGES.indexOf(PLAN_EXCLUSION_STAGE[r])));
    if (first > furthest) furthest = first;
  }
  return furthest < 0 ? "no_product" : STAGE_CAUSE[PLAN_SELECTION_STAGES[furthest]!];
}

/** Один предмет комнаты (роль: диван, кровать…): выбран или остался пустым, с кандидатами и причинами. */
export const planItem = z
  .object({
    role: z.string().min(1).max(64),
    outcome: z.enum(["chosen", "empty"]),
    chosen_product_id: productId.nullable(),
    choice_reason: planChoiceReason.nullable(),
    empty_cause: planEmptyCause.nullable(),
    /** Предмет не удалось оценить из-за сбоя обработки (не из-за данных). */
    processing_failed: z.boolean(),
    candidates: z.array(planCandidate).max(PLAN_SELECTION_CANDIDATES_MAX),
  })
  .strict()
  .superRefine((it, ctx) => {
    const bad = (message: string, path: string) => ctx.addIssue({ code: "custom", message, path: [path] });
    const chosen = it.candidates.filter((c) => c.decision === "chosen");
    const eligible = it.candidates.filter((c) => c.decision === "eligible");
    const ids = it.candidates.map((c) => c.product_id);
    if (new Set(ids).size !== ids.length) bad("один товар среди кандидатов дважды", "candidates");
    if (it.outcome === "chosen") {
      if (chosen.length !== 1) bad("предмет выбран ⇒ ровно один выбранный кандидат", "candidates");
      if (it.chosen_product_id === null || chosen[0]?.product_id !== it.chosen_product_id) bad("выбранный товар не совпадает с отметкой среди кандидатов", "chosen_product_id");
      if (it.choice_reason === null) bad("выбран без причины выбора: нечем объяснить", "choice_reason");
      if (it.choice_reason === "only_suitable" && eligible.length > 0) bad("«единственный подходящий», а допущены ещё кандидаты", "choice_reason");
      if (it.empty_cause !== null) bad("у выбранного предмета причины пустоты нет", "empty_cause");
      if (it.processing_failed) bad("сбой обработки бывает только у пустого предмета", "processing_failed");
    } else {
      if (chosen.length > 0) bad("предмет пуст, а среди кандидатов есть выбранный", "candidates");
      if (it.chosen_product_id !== null) bad("предмет пуст ⇒ выбранного товара нет", "chosen_product_id");
      if (it.choice_reason !== null) bad("у пустого предмета причины выбора нет", "choice_reason");
      if (eligible.length > 0 && !it.processing_failed) bad("допущенный кандидат есть, а предмет пуст — без сбоя обработки так не бывает", "candidates");
      const cause = planEmptyCauseOf(it);
      if (it.empty_cause !== cause) bad(`причина пустоты не сходится с кандидатами: ожидалась «${cause}»`, "empty_cause");
    }
  });
export type PlanItem = z.infer<typeof planItem>;

/** Комната: её стиль (если задан) и предметы. Роль в комнате не повторяется. */
export const planRoom = z
  .object({
    room_id: trialPageRoomId,
    style: styleId.nullable(),
    items: z.array(planItem).min(1).max(PLAN_SELECTION_ITEMS_MAX),
  })
  .strict()
  .superRefine((r, ctx) => {
    const roles = r.items.map((i) => i.role);
    if (new Set(roles).size !== roles.length) ctx.addIssue({ code: "custom", message: "роль в комнате дважды", path: ["items"] });
  });
export type PlanRoom = z.infer<typeof planRoom>;

/** Запись подбора одной версии квартиры. Версии каталога и правил — чтобы подбор можно было воспроизвести и объяснить. */
export const planSelection = z
  .object({
    apartment_version: z.number().int().positive(),
    catalog_version: z.string().min(1).max(64),
    rules_version: z.string().min(1).max(64),
    decided_at: z.string().datetime({ offset: true }),
    rooms: z.array(planRoom).min(1).max(PLAN_SELECTION_ROOMS_MAX),
  })
  .strict()
  .superRefine((s, ctx) => {
    const ids = s.rooms.map((r) => r.room_id);
    if (new Set(ids).size !== ids.length) ctx.addIssue({ code: "custom", message: "комната дважды", path: ["rooms"] });
  });
export type PlanSelection = z.infer<typeof planSelection>;

/** Запись из любого входа: верная — она, иначе `null` (вызывающий сам решает, что ответить). */
export function parsePlanSelection(x: unknown): PlanSelection | null {
  const r = planSelection.safeParse(x);
  return r.success ? r.data : null;
}

export type PlanSelectionSummary = {
  rooms: number;
  items: number;
  chosen: number;
  empty: number;
  /** Сколько предметов пусто по каждой причине; нулевые не выводятся. */
  byCause: Partial<Record<PlanEmptyCause, number>>;
  /** Комнаты, где не выбран НИ ОДИН предмет («пустые комнаты»), в порядке записи. */
  emptyRooms: string[];
};

/** Сводка для показа владельцу: сколько выбрано, сколько пусто и почему, какие комнаты остались совсем пустыми. */
export function planSelectionSummary(s: Pick<PlanSelection, "rooms">): PlanSelectionSummary {
  const out: PlanSelectionSummary = { rooms: s.rooms.length, items: 0, chosen: 0, empty: 0, byCause: {}, emptyRooms: [] };
  for (const room of s.rooms) {
    let chosenHere = 0;
    for (const it of room.items) {
      out.items++;
      if (it.outcome === "chosen") { out.chosen++; chosenHere++; continue; }
      out.empty++;
      if (it.empty_cause !== null) out.byCause[it.empty_cause] = (out.byCause[it.empty_cause] ?? 0) + 1;
    }
    if (chosenHere === 0) out.emptyRooms.push(room.room_id);
  }
  return out;
}

/** Что именно выбрано — для воспроизведения подбора: комната, роль, товар, версия модели (порядок записи). */
export function planSelectionChosen(s: Pick<PlanSelection, "rooms">): { room_id: string; role: string; product_id: string; model_version: string }[] {
  const out: { room_id: string; role: string; product_id: string; model_version: string }[] = [];
  for (const room of s.rooms) {
    for (const it of room.items) {
      const c = it.outcome === "chosen" ? it.candidates.find((x) => x.decision === "chosen") : undefined;
      if (c && c.model_version !== null) out.push({ room_id: room.room_id, role: it.role, product_id: c.product_id, model_version: c.model_version });
    }
  }
  return out;
}
