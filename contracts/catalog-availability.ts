// Контракт наличия товара каталога (Z3417, задача плана Астры №128, О9). Одно место, где записано, чем «молчание сайта» отличается от «товара нет».
// Источник понятий — честная модель наличия (`tools/scout/005-stock-model.sql`, `.memory_bank/core/stock-and-dims.md`): правило владельца «404 и сбои сайта ≠ нет в наличии»,
// «антибот не дёргаем — неизвестно». Поля пишет только `stock_truth.reconcile()`; здесь — их форма для читателей (экраны, ручки) и проверка согласованности.
// Три разных факта: что известно о наличии товара (`state`), есть ли страница карточки (`page_state`), на чём держится «в наличии» (`basis`).

import { z } from "zod";

/** Что известно о наличии ТОВАРА (`products.availability_state`). `unknown` — не «нет», а «не знаем». */
export const availabilityState = z.enum(["in_stock", "out_of_stock", "unknown"]);
export type AvailabilityState = z.infer<typeof availabilityState>;

/** Есть ли страница карточки (`products.page_state`): `gone` — страницы нет (404 на текущей ссылке), `unknown` — не удалось узнать. */
export const pageState = z.enum(["alive", "gone", "unknown"]);
export type PageState = z.infer<typeof pageState>;

/** На чём держится «в наличии» (`products.availability_basis`): `page` — принятое свидетельство со страницы, `feed` — только фид, `none` — товара нет и в фиде. */
export const availabilityBasis = z.enum(["page", "feed", "none"]);
export type AvailabilityBasis = z.infer<typeof availabilityBasis>;

/** Наличие товара как его отдаёт каталог. Время — ISO-строка; `evidence_at` — последнее РЕШАЮЩЕЕ наблюдение (есть / нет в наличии / страницы нет), `probe_at` — последняя ПОПЫТКА любого исхода. */
export const catalogAvailabilityBase = z.object({
  state: availabilityState,
  page_state: pageState,
  basis: availabilityBasis,
  evidence_at: z.string().datetime({ offset: true }).nullable(),
  probe_at: z.string().datetime({ offset: true }).nullable(),
});

/** Согласованность полей (из описания модели в `005-stock-model.sql`): нарушение — ошибка данных, а не «ещё один вид наличия». */
export const catalogAvailability = catalogAvailabilityBase.superRefine((a, ctx) => {
  const bad = (message: string, path: string) => ctx.addIssue({ code: "custom", message, path: [path] });
  if (a.state === "in_stock" && a.basis === "none") bad("«в наличии» не может опираться на «товара нет и в фиде»", "basis");
  if (a.state === "in_stock" && a.basis === "page") {
    if (a.page_state !== "alive") bad("«в наличии» по странице требует живой страницы", "page_state");
    if (a.evidence_at === null) bad("«в наличии» по странице требует времени решающего наблюдения", "evidence_at");
  }
  if (a.state !== "in_stock" && a.basis === "page") bad("основание «страница» бывает только у «в наличии»", "basis");
  if (a.state === "out_of_stock" && a.evidence_at === null) bad("«нет в наличии» без решающего наблюдения не бывает", "evidence_at");
  if (a.evidence_at !== null && a.probe_at !== null && Date.parse(a.probe_at) < Date.parse(a.evidence_at)) bad("попытка не может быть раньше решающего наблюдения", "probe_at");
});
export type CatalogAvailability = z.infer<typeof catalogAvailability>;

/**
 * Что показать о наличии. Главное различие: `site_silent` (проверяли, сайт не дал решающего ответа — сбой, антибот, ничего не понятно) —
 * НЕ то же, что `out_of_stock` (сайт ответил «нет в наличии») и НЕ то же, что `page_gone` (сайт ответил «страницы нет»). Молчание ≠ отсутствие.
 *  - `in_stock`     — наличие подтверждено (страницей или фидом);
 *  - `out_of_stock` — сайт ответил: нет в наличии;
 *  - `page_gone`    — сайт ответил: страницы товара нет (это не «нет в наличии»: товар могли перенести);
 *  - `site_silent`  — были попытки проверки, решающего ответа нет;
 *  - `unchecked`    — наличие не известно и проверок не было.
 */
export type AvailabilityVerdict = "in_stock" | "out_of_stock" | "page_gone" | "site_silent" | "unchecked";

export function availabilityVerdict(a: CatalogAvailability): AvailabilityVerdict {
  if (a.state === "in_stock") return "in_stock";
  if (a.state === "out_of_stock") return "out_of_stock";
  if (a.page_state === "gone") return "page_gone";
  return a.probe_at !== null ? "site_silent" : "unchecked";
}

/** Привычная тройка экрана «Магазины» (`contracts/magaziny.ts`, `nalichie`): «нет» ставится ТОЛЬКО когда сайт ответил «нет в наличии»; молчание, отсутствие страницы и непроверенное — «?». */
export function toScreenNalichie(a: CatalogAvailability): "есть" | "нет" | "?" {
  const v = availabilityVerdict(a);
  return v === "in_stock" ? "есть" : v === "out_of_stock" ? "нет" : "?";
}
