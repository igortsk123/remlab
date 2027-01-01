// Результат выполненной замены снятого товара — что №5 (/try) передаёт кабинету ПОСЛЕ подбора и проверки размещения (Z4205, задача плана Астры №1056, О7→О9; замена БЕСПЛАТНА, TG 2000).
// Чем отличается от `contracts/product-replacement.ts` (№1052): там — РЕШЕНИЕ подбора (критерии, все кандидаты, причины «не взяли»); здесь — ЗАПИСЬ О СДЕЛАННОМ в одной комнате:
// прежний и новый товар, версии их моделей, комната, причина выбора и итог проверки размещения. Из неё кабинет строит строку истории тура; своей оценки не считает и замену не делает.
// Чистые данные и функции: без базы, сети, времени. Хранение — №1057/1058 и таблицы тура; показ — экраны. Сверка с решением подбора — `replacementDisagreements`.
// Молчание сайта ≠ «нет в наличии» (Z4201): прежний товар снимают только по подтверждённому отсутствию, поэтому `previous.availability` — ровно два значения.

import { z } from "zod";
import { exclusionSummary, replacementExclusionReason, replacementOutcome, type ReplacementResult as ReplacementDecision } from "@/contracts/product-replacement";

const productId = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);
const roomId = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);
const modelVersion = z.string().min(1).max(64);
const unique = (a: readonly unknown[]): boolean => new Set(a).size === a.length;

/** Почему выбрана именно эта замена — порядок предпочтения из плана Астры (§ 3.2): стиль, размеры и расстановка, цвет и материал, цена, устойчивость наличия.
 *  `only_candidate` — прошёл допуск один. Числовых весов здесь нет: их проверяют на реальных примерах (№5). */
export const REPLACEMENT_CHOICE_REASONS = ["style_match", "size_fit", "color_material", "price_close", "stable_availability", "only_candidate"] as const;
export const replacementChoiceReason = z.enum(REPLACEMENT_CHOICE_REASONS);
export type ReplacementChoiceReason = z.infer<typeof replacementChoiceReason>;

export const REPLACEMENT_CHOICE_LABEL: Readonly<Record<ReplacementChoiceReason, string>> = {
  style_match: "подходит по стилю комнаты",
  size_fit: "близок по размерам, расстановка сохранилась",
  color_material: "близок по цвету и материалу",
  price_close: "близок по цене",
  stable_availability: "устойчиво есть в наличии",
  only_candidate: "единственный подходящий",
};

/** Итог проверки размещения №5: `fits` — встал; `overlap` — пересёкся с другим предметом; `blocks_passage` — перекрыл проход или дверь; `out_of_room` — не вошёл в выделенное место;
 *  `not_checked` — до проверки дело не дошло (подходящих кандидатов не было). Заменой считается только `fits`. */
export const replacementPlacement = z.enum(["fits", "overlap", "blocks_passage", "out_of_room", "not_checked"]);
export type ReplacementPlacement = z.infer<typeof replacementPlacement>;

/** Прежний товар: версия его модели в туре и подтверждённая причина снятия (страница магазина ответила «нет в наличии» или страницы больше нет). */
export const replacedProduct = z
  .object({ product_id: productId, model_version: modelVersion, availability: z.enum(["out_of_stock", "page_gone"]) })
  .strict();

export const newProduct = z.object({ product_id: productId, model_version: modelVersion }).strict();

/** Запись о выполненной замене в одной комнате. `replaced` — новый товар стоит в туре; `none_suitable` — подходящей замены нет, тур остаётся с прежним (это ответ, а не ошибка). */
export const appliedReplacement = z
  .object({
    request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
    room_id: roomId,
    previous: replacedProduct,
    outcome: replacementOutcome,
    replacement: newProduct.nullable(),
    choice_reasons: z.array(replacementChoiceReason).max(REPLACEMENT_CHOICE_REASONS.length),
    exclusion_reasons: z.array(replacementExclusionReason).max(replacementExclusionReason.options.length),
    placement: replacementPlacement,
    decided_at: z.string().datetime({ offset: true }),
    billing: z.object({ units: z.literal(0) }).strict(),
  })
  .strict()
  .superRefine((r, ctx) => {
    const bad = (message: string, path: string) => ctx.addIssue({ code: "custom", message, path: [path] });
    if (!unique(r.choice_reasons)) bad("одна причина выбора дважды", "choice_reasons");
    if (!unique(r.exclusion_reasons)) bad("одна причина исключения дважды", "exclusion_reasons");
    if (r.outcome === "chosen") {
      if (!r.replacement) bad("замена выполнена, а нового товара нет", "replacement");
      if (r.replacement && r.replacement.product_id === r.previous.product_id) bad("замена не может быть самим снятым товаром", "replacement");
      if (r.choice_reasons.length === 0) bad("выбор без причины: владелец не поймёт, почему именно этот", "choice_reasons");
      if (r.exclusion_reasons.length > 0) bad("замена найдена — причин исключения в записи нет", "exclusion_reasons");
      if (r.placement !== "fits") bad("поставить можно только то, что прошло проверку размещения", "placement");
    } else {
      if (r.replacement !== null) bad("подходящей замены нет, а новый товар указан", "replacement");
      if (r.choice_reasons.length > 0) bad("подходящей замены нет — причин выбора быть не может", "choice_reasons");
      if (r.placement === "fits") bad("размещение «встал» при ответе «подходящей нет»", "placement");
    }
  });
export type AppliedReplacement = z.infer<typeof appliedReplacement>;

/** Сверка записи с решением подбора (№1052): что записал №5 должно совпадать с тем, что решено. → список расхождений по-русски (пусто — согласовано). */
export function replacementDisagreements(a: AppliedReplacement, d: ReplacementDecision): string[] {
  const out: string[] = [];
  if (a.request_id !== d.request_id) out.push("номер запроса другой");
  if (a.room_id !== d.criteria.room_id) out.push("комната другая");
  if (a.previous.product_id !== d.criteria.original_product_id) out.push("прежний товар другой");
  if (a.outcome !== d.outcome) out.push("итог другой");
  if ((a.replacement?.product_id ?? null) !== d.chosen_product_id) out.push("новый товар не тот, что выбран");
  const chosen = d.candidates.find((c) => c.decision === "chosen");
  if (a.replacement && chosen && a.replacement.model_version !== chosen.model_version) out.push("версия модели нового товара не та, что выбрана");
  if (a.outcome === "none_suitable") {
    const had = Object.keys(exclusionSummary(d)).sort().join(",");
    if ([...a.exclusion_reasons].sort().join(",") !== had) out.push("причины исключения не совпадают с решением");
  }
  return out;
}

/** Строка для истории тура: простыми словами, с причиной и «дополнительных списаний нет». Названия товаров подставляет вызывающий (кабинет знает их из каталога). */
export function replacementHistoryText(a: AppliedReplacement, nameOf: (productId: string) => string): string {
  const old = nameOf(a.previous.product_id);
  const why = a.previous.availability === "page_gone" ? "страницы прежнего товара в магазине больше нет" : "прежнего товара нет в наличии";
  if (a.outcome === "chosen" && a.replacement) {
    const reasons = a.choice_reasons.map((x) => REPLACEMENT_CHOICE_LABEL[x]).join(", ");
    return `«${old}» заменён на «${nameOf(a.replacement.product_id)}». Причина — ${why}. Выбран: ${reasons}. Дополнительных списаний нет.`;
  }
  return `Для «${old}» подходящей замены пока нет (${why}). Тур остаётся с прежней расстановкой. Дополнительных списаний нет.`;
}
