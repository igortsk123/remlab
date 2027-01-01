// Событие «наличие товара изменилось» (Z4200, задача плана Астры №1051, О9→О6, №7). Одно описание для тех, кто потом ищет замену снятому товару (№1052–1055):
// товар, регион, прежнее и новое состояние, время, источник и версия. Главное различие — «источник не ответил» НЕ то же, что «товара нет»: сбой записывается отдельным исходом
// и состояния «нет в наличии» не несёт (правило владельца: 404 и сбои сайта ≠ нет в наличии; контракт наличия — `contracts/catalog-availability.ts`, №128).
//
// Откуда слова. Состояния и основание — те же, что в `product_city_availability` (`tools/scout/020-gorod-nalichie.sql`): state in_stock|out_of_stock|unknown, basis page|feed.
// Регион — ключ города из реестра `tools/scout/rules/cities.json` (сейчас `moskva`); строки для города нет = «город неизвестен», это не событие. Товар — пара `shop_mid + external_id`
// (ключ `products` и `product_city_availability`; id карточки на сайте `<mid>_<external_id>` — `contracts/magaziny.ts`). Общая связь «товар → модель → квартира» (№1041) ещё не принята:
// когда она появится, ссылку на товар здесь заменяет её тип (`productRef` — единственное место).
// Коды сбоя источника — из `tools/scout/stock_check.py` (причины проверки страницы: `challenge` — антибот, `timeout`, `no_signal`) и два общих (`http_error`, `parse_error`).
// Версия — номер события по паре «товар × регион», растёт с каждым принятым событием: по нему потребитель отличает запоздавшее событие от свежего (№1055), сам порядок не вычисляя.
// Контракт пока нигде не подключён: потребителей нет, ничего из работающего не меняется.

import { z } from "zod";
import { availabilityBasis, availabilityState } from "@/contracts/catalog-availability";

/** Товар: магазин (`mid`) и внешний номер. Тот же ключ, что у `products`. */
export const productRef = z.object({
  shop_mid: z.number().int().positive(),
  external_id: z.string().min(1).max(120).regex(/^\S+$/, "внешний номер без пробелов"),
}).strict();
export type ProductRef = z.infer<typeof productRef>;

/** Регион — ключ города из реестра городов наличия, не название. */
export const regionKey = z.string().regex(/^[a-z][a-z0-9_]{1,39}$/, "ключ региона: латиница, цифры, _");

/** Время события — ISO с часовым поясом (как `evidence_at` в контракте наличия). */
const at = z.string().datetime({ offset: true });

/** Откуда пришло свидетельство: страница магазина или фид; `ref` — необязательная подсказка «какая именно» (хост, имя фида). */
export const changeSource = z.object({
  kind: availabilityBasis.exclude(["none"]),
  ref: z.string().min(1).max(200).optional(),
}).strict();
export type ChangeSource = z.infer<typeof changeSource>;

/** Почему источник не дал ответа. Это причины СБОЯ, а не наличия: ни одна не означает «нет в наличии». */
export const sourceErrorCode = z.enum(["timeout", "challenge", "no_signal", "http_error", "parse_error"]);
export type SourceErrorCode = z.infer<typeof sourceErrorCode>;

const common = {
  product: productRef,
  region: regionKey,
  at,
  source: changeSource,
  /** Номер события по паре «товар × регион», с 1. */
  version: z.number().int().min(1).max(2_000_000_000),
};

/** Состояние наличия изменилось: было `from`, стало `to` — и они разные. `from` = unknown — о товаре в регионе до этого не знали. */
export const availabilityChanged = z.object({
  ...common,
  outcome: z.literal("changed"),
  from: availabilityState,
  to: availabilityState,
}).strict().refine((e) => e.from !== e.to, { message: "прежнее и новое состояние совпадают — это не изменение", path: ["to"] });

/** Источник не ответил. Нового состояния нет вовсе: прежнее (`from`) остаётся как было, а не становится «нет в наличии». */
export const availabilitySourceError = z.object({
  ...common,
  outcome: z.literal("source_error"),
  from: availabilityState,
  error: z.object({ code: sourceErrorCode, message: z.string().min(1).max(200).optional() }).strict(),
}).strict();

export const catalogAvailabilityChange = z.union([availabilityChanged, availabilitySourceError]);
export type CatalogAvailabilityChange = z.infer<typeof catalogAvailabilityChange>;

/**
 * Что значит событие для потребителя (замена товара, №1052–1055):
 *  - `lost`         — сайт ответил «нет в наличии» (`to` = out_of_stock);
 *  - `restored`     — снова в наличии (`to` = in_stock);
 *  - `unknown`      — узнать не удалось как факт (`to` = unknown, например «страницы нет» или фид перестал подтверждать): заменять нельзя, искать причину;
 *  - `source_error` — источник не ответил: ни потеря, ни возврат.
 */
export type AvailabilityChangeKind = "lost" | "restored" | "unknown" | "source_error";

export function availabilityChangeKind(e: CatalogAvailabilityChange): AvailabilityChangeKind {
  if (e.outcome === "source_error") return "source_error";
  return e.to === "out_of_stock" ? "lost" : e.to === "in_stock" ? "restored" : "unknown";
}

/** Свежее ли событие `a` относительно `b` для той же пары «товар × регион»: больше версия — свежее; при равной версии свежее то, что позже по времени. Разные пары сравнивать нельзя. */
export function isNewerChange(a: CatalogAvailabilityChange, b: CatalogAvailabilityChange): boolean {
  if (a.product.shop_mid !== b.product.shop_mid || a.product.external_id !== b.product.external_id || a.region !== b.region) {
    throw new Error("сравниваются события разных пар «товар × регион»");
  }
  return a.version !== b.version ? a.version > b.version : Date.parse(a.at) > Date.parse(b.at);
}
