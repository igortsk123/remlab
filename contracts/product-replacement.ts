// Контракт подбора замены снятого товара (Z4201, задача плана Астры №1052, О9→О7; правило TG 2000 — замена БЕСПЛАТНА).
// Одно место, где записано: по каким критериям ищут замену и что получилось, включая причины, по которым кандидата НЕ взяли.
// Кто что делает: решение принимает №5 (/try) по данным №7 (товары, наличие) и №2 (модели); кабинет только ПОКАЗЫВАЕТ причины и историю — своей оценки не вычисляет
// и подбор не делает. Критерии допуска одинаковы для исходного товара и для замены (№1017/1018/1044): принятая владельцем, готовая, доступная модель.
// Наличие — словарь `contracts/catalog-availability.ts` (молчание сайта ≠ «нет в наличии»): «неизвестно» — отдельная причина, а не «нет».
// Форма хранения контракт не задаёт: он описывает только то, что видит читатель (ответ №5, запись в истории тура, №1056 `replacement-result`).

import { z } from "zod";
import type { AvailabilityVerdict } from "@/contracts/catalog-availability";

const productId = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);
const roomId = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);
const mm = z.number().int().positive().max(100_000);

/** Почему кандидата НЕ взяли. Закрытый список: новая причина — правка контракта, а не строка «как получилось».
 *  `not_accepted` — модель не принята владельцем; `not_ready` — модели ещё нет или она не собрана; `unavailable` — сайт ответил «нет в наличии» или страницы нет;
 *  `availability_unknown` — наличие не известно (сайт молчит): НЕ то же, что «нет»; `other_region` — не продаётся в регионе тура; `size_mismatch` — не помещается;
 *  `style_mismatch` — не подходит по стилю/группе; `same_product` — это сам снятый товар; `already_in_room` — такой уже стоит в комнате;
 *  `placement_failed` — №5 проверил размещение, не встало. */
export const replacementExclusionReason = z.enum([
  "not_accepted",
  "not_ready",
  "unavailable",
  "availability_unknown",
  "other_region",
  "size_mismatch",
  "style_mismatch",
  "same_product",
  "already_in_room",
  "placement_failed",
]);
export type ReplacementExclusionReason = z.infer<typeof replacementExclusionReason>;

/** Наличие кандидата — те же пять значений, что `availabilityVerdict()` в `contracts/catalog-availability.ts`. */
export const replacementAvailability = z.enum(["in_stock", "out_of_stock", "page_gone", "site_silent", "unchecked"]);
// Сверка с источником на этапе типов: значение одного словаря обязано годиться в другой (разошлись — не соберётся).
const _availabilityMatches: (v: AvailabilityVerdict) => z.infer<typeof replacementAvailability> = (v) => v;
void _availabilityMatches;

/** Критерии поиска замены. `require` — допуск модели, его НЕЛЬЗЯ ослабить ни для замены, ни для исходного: три `true` закрыты литералом. */
export const replacementCriteria = z
  .object({
    original_product_id: productId,
    region: z.string().regex(/^[A-Za-z]{2,8}(-[A-Za-z0-9]{1,8})?$/),
    room_id: roomId,
    role: z.string().min(1).max(64).nullable(),
    footprint_mm: z.object({ width: mm, depth: mm, height: mm }).strict().nullable(),
    style: z.string().min(1).max(64).nullable(),
    require: z.object({ accepted: z.literal(true), ready: z.literal(true), available: z.literal(true) }).strict(),
  })
  .strict();
export type ReplacementCriteria = z.infer<typeof replacementCriteria>;

/** Один кандидат: взят (`chosen`), отклонён (`excluded`, причины обязательны) или прошёл допуск, но не выбран (`eligible`). */
export const replacementCandidate = z
  .object({
    product_id: productId,
    model_version: z.string().min(1).max(64).nullable(),
    availability: replacementAvailability,
    decision: z.enum(["chosen", "eligible", "excluded"]),
    reasons: z.array(replacementExclusionReason).max(replacementExclusionReason.options.length),
  })
  .strict()
  .superRefine((c, ctx) => {
    const bad = (message: string, path: string) => ctx.addIssue({ code: "custom", message, path: [path] });
    if (c.decision === "excluded" && c.reasons.length === 0) bad("отклонённый кандидат без причины: читатель не поймёт, почему", "reasons");
    if (c.decision !== "excluded" && c.reasons.length > 0) bad("причины исключения бывают только у отклонённого", "reasons");
    if (new Set(c.reasons).size !== c.reasons.length) bad("одна причина дважды", "reasons");
    if (c.decision === "chosen" && c.model_version === null) bad("выбранный товар без версии модели: замену нечем показать", "model_version");
    if (c.decision === "chosen" && c.availability !== "in_stock") bad("выбрать можно только товар «в наличии» по странице", "availability");
  });
export type ReplacementCandidate = z.infer<typeof replacementCandidate>;

/** Итог: `chosen` — замена найдена; `none_suitable` — подходящей нет (это ответ, а не ошибка: тур остаётся с прежним товаром, владельцу видны причины). */
export const replacementOutcome = z.enum(["chosen", "none_suitable"]);

/** Результат подбора. Замена бесплатна: `billing.units` — всегда 0 (пакет, резерв и закрытые итоги не меняются). */
export const replacementResult = z
  .object({
    request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
    criteria: replacementCriteria,
    outcome: replacementOutcome,
    chosen_product_id: productId.nullable(),
    candidates: z.array(replacementCandidate).max(500),
    catalog_version: z.string().min(1).max(64),
    decided_at: z.string().datetime({ offset: true }),
    billing: z.object({ units: z.literal(0) }).strict(),
  })
  .strict()
  .superRefine((r, ctx) => {
    const bad = (message: string, path: string) => ctx.addIssue({ code: "custom", message, path: [path] });
    const chosen = r.candidates.filter((c) => c.decision === "chosen");
    const ids = r.candidates.map((c) => c.product_id);
    if (new Set(ids).size !== ids.length) bad("один товар среди кандидатов дважды", "candidates");
    if (r.outcome === "chosen") {
      if (chosen.length !== 1) bad("замена найдена ⇒ ровно один выбранный кандидат", "candidates");
      if (r.chosen_product_id === null || chosen[0]?.product_id !== r.chosen_product_id) bad("выбранный товар не совпадает с отметкой среди кандидатов", "chosen_product_id");
      if (r.chosen_product_id === r.criteria.original_product_id) bad("замена не может быть самим снятым товаром", "chosen_product_id");
    } else {
      if (chosen.length > 0) bad("подходящей нет, а среди кандидатов есть выбранный", "candidates");
      if (r.chosen_product_id !== null) bad("подходящей нет ⇒ выбранного товара нет", "chosen_product_id");
    }
    const original = r.candidates.find((c) => c.product_id === r.criteria.original_product_id);
    if (original && original.decision !== "chosen" && !(original.decision === "excluded" && original.reasons.includes("same_product"))) bad("сам снятый товар среди кандидатов — только отклонённым по причине «same_product»", "candidates");
  });
export type ReplacementResult = z.infer<typeof replacementResult>;

/** Сводка для показа «почему не подошли»: сколько кандидатов отклонено по каждой причине (кандидат с двумя причинами считается в обеих). Нулевые причины не выводятся. */
export function exclusionSummary(r: Pick<ReplacementResult, "candidates">): Partial<Record<ReplacementExclusionReason, number>> {
  const out: Partial<Record<ReplacementExclusionReason, number>> = {};
  for (const c of r.candidates) {
    if (c.decision !== "excluded") continue;
    for (const reason of c.reasons) out[reason] = (out[reason] ?? 0) + 1;
  }
  return out;
}
