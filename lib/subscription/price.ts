// Цена Пакета подписки и «наибольшее целое по ступени» (Приложение № 2, п. 3 и п. 7). Сетка одна — `packPrice` (`pakety.json`), та же, что у разового счёта.

import PAKETY from "@/lib/partner-api/pakety.json";
import { packPrice } from "@/lib/partner-api/limit";
import { MAX_SIZE } from "@/lib/admin/partners-view";

/** Пакет объёма `qty`: цена за штуку по ступени ЭТОГО объёма и сумма, руб. */
export function subPrice(qty: number): { unit: number; sum: number } {
  const unit = packPrice(qty);
  return { unit, sum: unit * qty };
}

export type Largest = { qty: number; unit: number; costKop: number; restKop: number };

/**
 * Наибольшее целое число Планировок, стоимость которых по цене СВОЕЙ ступени не больше суммы (п. 7: «по запросу Заказчика вместо доплаты»).
 * Стоимость не растёт ровно: 99 шт. по 149 = 14 751, а 100 шт. по 130 = 13 000 — поэтому берём лучшую ступень, а не первую подходящую.
 * Пример: 19 900 → 153 шт. по 130 = 19 890, остаток 10 (на 250 по 120 = 30 000 не хватает). Сумма — в копейках. Нет ни одной штуки — null.
 */
export function largestForSum(sumKop: number): Largest | null {
  if (!Number.isSafeInteger(sumKop) || sumKop < 0) throw new Error("bad_sum");
  const tiers = [...PAKETY.ot].sort((a, b) => a.ot - b.ot);
  let best: Largest | null = null;
  tiers.forEach((t, i) => {
    const to = i + 1 < tiers.length ? tiers[i + 1]!.ot - 1 : MAX_SIZE;
    const n = Math.min(to, Math.floor(sumKop / (t.rub * 100)));
    if (n >= t.ot && (!best || n > best.qty)) best = { qty: n, unit: t.rub, costKop: n * t.rub * 100, restKop: sumKop - n * t.rub * 100 };
  });
  return best;
}
