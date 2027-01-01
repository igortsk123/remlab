// Контракт наличия товара каталога (Z3417, задача плана Астры №128, О9). Одно место, где записано, чем «молчание сайта» отличается от «товара нет».
// Источник понятий — честная модель наличия (`tools/scout/005-stock-model.sql`, `.memory_bank/core/stock-and-dims.md`): правило владельца «404 и сбои сайта ≠ нет в наличии»,
// «антибот не дёргаем — неизвестно». Поля пишет только `stock_truth.reconcile()` (`DERIVED_SQL`, `BASIS_SQL` в `tools/scout/stock_truth.py`); здесь — их форма для читателей
// (экраны, ручки) и проверка согласованности. Правила согласованности выведены из того, что `reconcile()` РЕАЛЬНО пишет, и сверены с `products` (dev-БД, 31.12: 50 463 строки,
// 8 сочетаний полей, все проходят; сочетания и числа — в `tests/unit/catalog-availability.test.ts`).
// Три разных факта: что известно о наличии товара (`state`), есть ли страница карточки (`page_state`), на чём держится вывод (`basis`).
//
// Как их пишет `reconcile()` по вердикту страницы по ТЕКУЩЕЙ ссылке (`page_verdict`):
//   alive   → state in_stock,     page_state alive,   basis page
//   oos     → state out_of_stock, page_state alive,   basis page   (страница жива и отвечает «нет в наличии»)
//   gone    → state unknown,      page_state gone,    basis page   (страницы нет — это НЕ «нет в наличии»)
//   прочее  → state unknown,      page_state unknown, basis feed (товар активен в фиде) или none (нет и в фиде)
// «В наличии» пишется ТОЛЬКО при живой странице: фид сам по себе даёт `unknown`/`feed`, а не `in_stock`.

import { z } from "zod";
import type { Nalichie, TovarKarta } from "@/contracts/magaziny";

/** Что известно о наличии ТОВАРА (`products.availability_state`). `unknown` — не «нет», а «не знаем». */
export const availabilityState = z.enum(["in_stock", "out_of_stock", "unknown"]);
export type AvailabilityState = z.infer<typeof availabilityState>;

/** Есть ли страница карточки (`products.page_state`): `alive` — страница отвечает (есть товар или «нет в наличии»), `gone` — страницы нет (404 на текущей ссылке), `unknown` — не удалось узнать. */
export const pageState = z.enum(["alive", "gone", "unknown"]);
export type PageState = z.infer<typeof pageState>;

/** На чём держится вывод (`products.availability_basis`): `page` — принятое решающее свидетельство со страницы (живая, «нет в наличии» или 404), `feed` — страницу не проверили или не смогли, товар активен в фиде, `none` — и страницы нет в свидетельствах, и товара нет в фиде. */
export const availabilityBasis = z.enum(["page", "feed", "none"]);
export type AvailabilityBasis = z.infer<typeof availabilityBasis>;

/** Наличие товара как его отдаёт каталог. Время — ISO-строка; `evidence_at` — последнее РЕШАЮЩЕЕ принятое наблюдение (есть / нет в наличии / страницы нет), `probe_at` — последняя ПОПЫТКА любого исхода. */
export const catalogAvailabilityBase = z.object({
  state: availabilityState,
  page_state: pageState,
  basis: availabilityBasis,
  evidence_at: z.string().datetime({ offset: true }).nullable(),
  probe_at: z.string().datetime({ offset: true }).nullable(),
});

/**
 * Согласованность полей: нарушение — ошибка данных, а не «ещё один вид наличия». Три правила, и ничего сверх того, что `reconcile()` гарантирует:
 *  1. есть решение по странице (`alive` или `gone`) ⇔ основание `page`;
 *  2. «в наличии» и «нет в наличии» бывают только при живой странице (`page_state = alive`); нет страницы или не знаем — `unknown`;
 *  3. попытка не бывает раньше решающего наблюдения.
 * Время решающего наблюдения НЕ требуется ни у «в наличии», ни у «нет в наличии»: `reconcile()` берёт `page_verdict` из `product_page_status`, а `evidence_at` — из принятых
 * наблюдений `product_page_observation`, и у них может не быть пары (статус есть, принятого наблюдения нет). Обратно тоже не следует: свидетельство есть, а состояние `unknown`/`none` —
 * ссылку карточки сменили, старое наблюдение не в счёт (65 таких строк в dev-БД).
 */
export const catalogAvailability = catalogAvailabilityBase.superRefine((a, ctx) => {
  const bad = (message: string, path: string) => ctx.addIssue({ code: "custom", message, path: [path] });
  if ((a.page_state !== "unknown") !== (a.basis === "page")) bad("основание «страница» бывает ровно тогда, когда о странице что-то решено (жива или нет)", "basis");
  if ((a.state !== "unknown") !== (a.page_state === "alive")) bad("«в наличии» и «нет в наличии» бывают только при живой странице", "state");
  if (a.evidence_at !== null && a.probe_at !== null && Date.parse(a.probe_at) < Date.parse(a.evidence_at)) bad("попытка не может быть раньше решающего наблюдения", "probe_at");
});
export type CatalogAvailability = z.infer<typeof catalogAvailability>;

/**
 * Что показать о наличии. Главное различие: `site_silent` (проверяли, сайт не дал решающего ответа — сбой, антибот, ничего не понятно) —
 * НЕ то же, что `out_of_stock` (сайт ответил «нет в наличии») и НЕ то же, что `page_gone` (сайт ответил «страницы нет»). Молчание ≠ отсутствие.
 *  - `in_stock`     — страница жива и показывает наличие (фид один «в наличии» не даёт);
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
export function toScreenNalichie(a: CatalogAvailability): Nalichie {
  const v = availabilityVerdict(a);
  return v === "in_stock" ? "есть" : v === "out_of_stock" ? "нет" : "?";
}

/** Словарь «на чём основано» карточки товара (`contracts/magaziny.ts`, `nalichie_svedeniya.osnovanie`): страница → `kartochka`, только фид → `fid`, ни там ни там → `net`. */
export function toScreenOsnovanie(a: CatalogAvailability): TovarKarta["nalichie_svedeniya"]["osnovanie"] {
  return a.basis === "page" ? "kartochka" : a.basis === "feed" ? "fid" : "net";
}
