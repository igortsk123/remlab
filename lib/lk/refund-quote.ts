// Расчёт денежного возврата остатка (Астра №964): сколько денег и из каких пакетов. Чистая функция — без базы и без записи в журнал;
// подачу (снятие количества) делает refund-request.ts, здесь только «сколько выйдет».
// Правила: возвращаются деньги только за ОПЛАЧЕННЫЕ пакеты (kind = paid, цена сохранена на пакете, TG 5542/5547) с несгоревшим остатком;
// пробный и подаренный пакеты денег не стоили, сгоревшее уже списано. Цена — та, что записана на конкретном пакете, а не по сегодняшней сетке.
// Частичный возврат снимает количество с пакетов в том же порядке, что и списание заданий: ближайшее сгорание первым (lib/partner-api/srok.ts).
// Деньги — целые копейки (цена numeric(10,2) × штуки), плавающих сумм нет.
// Осторожно с деньгами: непонятное — не возвращаем. Срок не разобрался как дата — пакет считается сгоревшим; остаток больше размера пакета (если размер передан) обрезается
// до размера; количество `null` — не «вернуть всё», а ошибка bad_qty (полный возврат — только когда количество не передано вовсе).

import type { PackLeft } from "@/lib/partner-api/srok";

/** `qty` — размер пакета; если передан, остаток выше размера не считается (за не купленное деньги не возвращаются). */
export type RefundPack = Pick<PackLeft, "id" | "kind" | "price" | "expiresAt" | "left"> & { qty?: number };

export type RefundLine = { packId: number; qty: number; priceKop: number; sumKop: number };

export type RefundError = "bad_qty" | "no_balance" | "too_much";

/** В отказе остаток, который деньгами не вернуть, — каждая штука в ровно одной графе: срок вышел (любой вид) → expired; иначе не оплаченный (пробный, подаренный) → notPaid; иначе оплаченный без годной цены → noPrice. */
export type RefundQuote =
  | { ok: true; full: boolean; qty: number; sumKop: number; lines: RefundLine[]; available: number; availableKop: number }
  | { ok: false; error: RefundError; available: number; availableKop: number; notPaid: number; expired: number; noPrice: number };

/** Цена за штуку в копейках; не число, меньше копейки и меньше — null (такой пакет деньгами не считается). */
export function priceKop(price: number | null | undefined): number | null {
  if (typeof price !== "number" || !Number.isFinite(price) || price <= 0) return null;
  const k = Math.round(price * 100);
  return k >= 1 ? k : null;
}

const expiresMs = (p: { expiresAt: string }): number => Date.parse(p.expiresAt);
const alive = (p: { expiresAt: string }, now: Date): boolean => expiresMs(p) > now.getTime();   // NaN (дата не разобралась) даёт false
const leftOf = (p: RefundPack): number => (typeof p.qty === "number" && p.qty >= 0 ? Math.min(p.left, p.qty) : p.left);

/** Пакеты, по которым можно вернуть деньги: оплаченные, с ценой, с остатком, срок не вышел. Старое сгорание первым (по моменту времени), при равенстве — меньший id. `left` уже с учётом размера пакета. */
export function refundable(packs: RefundPack[], now = new Date()): Array<RefundPack & { priceKop: number }> {
  const out: Array<RefundPack & { priceKop: number }> = [];
  for (const p of packs) {
    const k = priceKop(p.price);
    const left = leftOf(p);
    if (p.kind !== "paid" || k === null || !(left > 0) || !alive(p, now)) continue;
    out.push({ ...p, left, priceKop: k });
  }
  return out.sort((a, b) => expiresMs(a) - expiresMs(b) || a.id - b.id);
}

/**
 * Расчёт возврата. `qty` не задан (undefined) — полный возврат всего возвращаемого остатка; задан — частичный: целое, от 1 до доступного.
 * Отказ несёт, что осталось доступно (для подсказки «не больше N»), и сколько остатка деньгами не вернуть и почему.
 */
export function quoteRefund(packs: RefundPack[], qty?: number, now = new Date()): RefundQuote {
  const ok = refundable(packs, now);
  const available = ok.reduce((s, p) => s + p.left, 0);
  const availableKop = ok.reduce((s, p) => s + p.left * p.priceKop, 0);
  const fail = (error: RefundError): RefundQuote => {
    let notPaid = 0, expired = 0, noPrice = 0;
    for (const p of packs) {
      const left = leftOf(p);
      if (!(left > 0)) continue;
      if (!alive(p, now)) expired += left;
      else if (p.kind !== "paid") notPaid += left;
      else if (priceKop(p.price) === null) noPrice += left;
    }
    return { ok: false, error, available, availableKop, notPaid, expired, noPrice };
  };
  if (qty !== undefined && (!Number.isInteger(qty) || qty < 1)) return fail("bad_qty");
  if (available === 0) return fail("no_balance");
  const want = qty ?? available;
  if (want > available) return fail("too_much");
  const lines: RefundLine[] = [];
  let rest = want;
  for (const p of ok) {
    if (rest === 0) break;
    const take = Math.min(p.left, rest);
    lines.push({ packId: p.id, qty: take, priceKop: p.priceKop, sumKop: take * p.priceKop });
    rest -= take;
  }
  return { ok: true, full: want === available, qty: want, sumKop: lines.reduce((s, l) => s + l.sumKop, 0), lines, available, availableKop };
}
