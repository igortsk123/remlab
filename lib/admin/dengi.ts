// Защита денег в «Админ» (Z130, находка 1, директор 28.12): порог оповещения и суточный потолок ручных начислений.
// Числа — в `lib/admin/porogi.json`, не в коде. Всё, что считает потолок, работает в той же транзакции, что и запись начисления, под общим замком:
// два окна подряд не проскочат мимо потолка. Оповещение — после записи, служебным ботом (`LEADS_ADMIN_TG_*`, как счета и заявки), без ожидания ответа Telegram.

import { sql, type SQL } from "drizzle-orm";
import POROGI from "@/lib/admin/porogi.json";
import { ADMIN_TG_CHAT, ADMIN_TG_TOKEN, tgSend } from "@/lib/leads/tg";

export type Porogi = { alertQty: number; dailyQty: number };
export type Ex = { execute: (s: SQL) => PromiseLike<unknown> };

const DEFAULT: Porogi = { alertQty: 500, dailyQty: 2000 };
const posInt = (v: unknown, d: number): number => (typeof v === "number" && Number.isSafeInteger(v) && v > 0 ? v : d);

/** Пороги из файла; сломанное число — прежнее по умолчанию (500 / 2000), потолок не пропадает. */
export function porogi(raw: unknown = POROGI): Porogi {
  const r = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
  return { alertQty: posInt(r.alertQty, DEFAULT.alertQty), dailyQty: posInt(r.dailyQty, DEFAULT.dailyQty) };
}

export type DailyOver = { used: number; max: number };

/** Сколько планировок начислено РУКАМИ за последние 24 часа (корректировка вверх, пакет «тест»/«компенсация», первый пакет нового партнёра) — по журналу `admin_audit_log`.
 *  «Оплачено» по счёту не считается (оно ограничено счётом партнёра), уменьшения тоже. */
export async function handCredited24h(tx: Ex): Promise<number> {
  const r = (await tx.execute(sql`
    select coalesce(sum(greatest(case action when 'partner.package' then (detail->>'delta')::int when 'partner.adjust' then (detail->>'qty')::int
                                             when 'partner.create' then (detail->>'size')::int else 0 end, 0)), 0)::int as n
    from admin_audit_log
    where at > now() - interval '24 hours' and action in ('partner.package', 'partner.adjust', 'partner.create')
      and coalesce(detail->>'kind', '') <> 'paid' and not (detail ? 'invoiceId')`)) as unknown as { n: number }[];
  return Number(r[0]?.n ?? 0);
}

/** Влезает ли ещё `adding` планировок в суточный потолок. Звать ВНУТРИ транзакции записи: берёт общий замок, потом считает; `null` — можно, иначе сколько уже и какой потолок. */
export async function dailyOver(tx: Ex, adding: number, p: Porogi = porogi()): Promise<DailyOver | null> {
  if (adding <= 0) return null;
  await tx.execute(sql`select pg_advisory_xact_lock(hashtext('admin.dengi.cap'))`);
  const used = await handCredited24h(tx);
  return used + adding > p.dailyQty ? { used, max: p.dailyQty } : null;
}

/** Нужно ли сообщить владельцу: больше порога по модулю (и вверх, и вниз). */
export const isBig = (qty: number, p: Porogi = porogi()): boolean => Math.abs(qty) > p.alertQty;

const num = (n: number): string => n.toLocaleString("ru-RU").replace(/ /g, " ");

/** Текст сообщения владельцу. Без ключей и телефонов целиком: только маска «кто». */
export function bigText(o: { actor: string; what: "корректировка" | "пакет"; partner: string; qty: number; note?: string }): string {
  const sign = o.qty > 0 ? "+" : "−";
  return `❗ «Админ»: ${o.what} ${sign}${num(Math.abs(o.qty))} планировок — ${o.partner}\nКто: ${o.actor}${o.note ? `\n${o.note.slice(0, 200)}` : ""}\nБольше порога ${num(porogi().alertQty)}. Не вы — отзовите вход: «Выйти» в «Админ».`;
}

/** Сообщить владельцу (после записи). Без токена бота — молча; журнал при этом уже есть. Не ждём Telegram. */
export function notifyBig(o: Parameters<typeof bigText>[0], send: (text: string) => unknown = (t) => tgSend(ADMIN_TG_TOKEN(), ADMIN_TG_CHAT(), t)): boolean {
  if (!isBig(o.qty)) return false;
  try {
    void Promise.resolve(send(bigText(o))).catch(() => undefined);
  } catch {
    /* сбой отправки не откатывает начисление: журнал уже записан */
  }
  return true;
}
