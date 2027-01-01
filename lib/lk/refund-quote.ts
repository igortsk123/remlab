// Расчёт денежного возврата остатка (Астра №964): сколько денег и из каких пакетов. Чистая функция — без базы и без записи в журнал;
// подачу (снятие количества) делает refund-request.ts, здесь только «сколько выйдет».
// Правила: возвращаются деньги только за ОПЛАЧЕННЫЕ пакеты (kind = paid, цена сохранена на пакете, TG 5542/5547) с несгоревшим остатком;
// пробный и подаренный пакеты денег не стоили, сгоревшее уже списано. Цена — та, что записана на конкретном пакете, а не по сегодняшней сетке.
// Частичный возврат снимает количество с пакетов в том же порядке, что и списание заданий: ближайшее сгорание первым (lib/partner-api/srok.ts).
// Деньги — целые копейки (цена numeric(10,2) × штуки), плавающих сумм нет.

import type { PackLeft } from "@/lib/partner-api/srok";

export type RefundPack = Pick<PackLeft, "id" | "kind" | "price" | "expiresAt" | "left">;

export type RefundLine = { packId: number; qty: number; priceKop: number; sumKop: number };

export type RefundError = "bad_qty" | "no_balance" | "too_much";

export type RefundQuote =
  | { ok: true; full: boolean; qty: number; sumKop: number; lines: RefundLine[]; available: number; availableKop: number }
  | { ok: false; error: RefundError; available: number; availableKop: number; notPaid: number; expired: number };

/** Цена за штуку в копейках; не число, ноль и меньше — null (такой пакет деньгами не считается). */
export function priceKop(price: number | null | undefined): number | null {
  if (typeof price !== "number" || !Number.isFinite(price) || price <= 0) return null;
  return Math.round(price * 100);
}

/** Пакеты, по которым можно вернуть деньги: оплаченные, с ценой, с остатком, срок не вышел. Старое сгорание первым, при равенстве — меньший id. */
export function refundable(packs: RefundPack[], now = new Date()): Array<RefundPack & { priceKop: number }> {
  const out: Array<RefundPack & { priceKop: number }> = [];
  for (const p of packs) {
    const k = priceKop(p.price);
    if (p.kind !== "paid" || k === null || !(p.left > 0) || !(new Date(p.expiresAt).getTime() > now.getTime())) continue;
    out.push({ ...p, priceKop: k });
  }
  return out.sort((a, b) => a.expiresAt.localeCompare(b.expiresAt) || a.id - b.id);
}

/**
 * Расчёт возврата. `qty` не задан — полный возврат всего возвращаемого остатка; задан — частичный: целое, от 1 до доступного.
 * Отказ несёт, что осталось доступно (для подсказки «не больше N»), сколько остатка в пробных/подаренных пакетах и сколько сгорело по сроку.
 */
export function quoteRefund(packs: RefundPack[], qty?: number, now = new Date()): RefundQuote {
  const ok = refundable(packs, now);
  const available = ok.reduce((s, p) => s + p.left, 0);
  const availableKop = ok.reduce((s, p) => s + p.left * p.priceKop, 0);
  const fail = (error: RefundError): RefundQuote => ({
    ok: false, error, available, availableKop,
    notPaid: packs.filter((p) => p.kind !== "paid" && p.left > 0).reduce((s, p) => s + p.left, 0),
    expired: packs.filter((p) => p.left > 0 && !(new Date(p.expiresAt).getTime() > now.getTime())).reduce((s, p) => s + p.left, 0),
  });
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
