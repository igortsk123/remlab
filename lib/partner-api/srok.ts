// Срок пакета 12 месяцев (Z134, договор п. 2.5.1; владелец TG 5621, 25.12): «Пакет может быть использован в течение 12 месяцев с даты зачисления;
// неиспользованные по истечении срока Планировки сгорают, Исполнитель предупреждает Заказчика не позднее чем за 30 дней».
//
// Как устроено (миграция `db/init/082-partner-srok.sql`):
//  • у зачисления (test / paid / comp) есть `expires_at` (зачисление + 12 месяцев), у списания (reserve / extend / refund) и у строки сгорания — `pack_id`;
//  • остаток пакета = его размер + сумма строк с его `pack_id`; остаток партнёра — сумма ВСЕХ строк журнала, как и раньше (строка сгорания отрицательная);
//  • списываем из пакета с ближайшим сгоранием (при равенстве — старый); возврат («не план») — в пакет своего резерва; обе привязки ставит триггер журнала (082) — правило одно на любую запись;
//  • сгорание — ТОЛЬКО новая строка `expire` («Сгорело N (пакет от ДД.ММ.ГГГГ)»), старые строки не меняются; пишется само: при каждом резерве, продлении, чтении остатка
//    и раз в минуту таймером сигналов (`burnAll`);
//  • за 30 дней до сгорания пакета, где ещё что-то осталось, ставится одно письмо (`partner_limit_notice`, один пакет — одна строка): не больше 2 таких писем в месяц
//    партнёру, выключается тем же переключателем «писать партнёру» (`partners.low_mail`), что и письмо о малом остатке.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";

export const SROK_MONTHS = 12;
export const WARN_DAYS = 30;
/** Писем «пакет сгорит» одному партнёру в календарный месяц (по Москве). */
export const NOTICE_PER_MONTH = 2;

type Exec = { execute: (q: SQL) => Promise<unknown> };
const q = async <T>(ex: Exec, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

/** Зачисления партнёра с остатком каждого: `left` = размер + сумма строк журнала с его `pack_id` (списания минус возвраты, сгорание). */
export const PACKS = (where: SQL): SQL => sql`select t.id, t.partner_id, t.kind, t.qty, t.price_rub, t.created_at, t.expires_at,
    (t.qty + coalesce((select sum(c.qty) from partner_limit_ledger c where c.pack_id = t.id), 0))::int as left
  from partner_limit_ledger t where t.kind in ('test', 'paid', 'comp') and ${where}`;

/** Сгорание: пакеты партнёра, у которых срок вышел, а остаток есть, — строка `expire` на весь остаток. Повтор ничего не пишет (остаток уже 0). Сколько строк записано.
 *  Вызывать, когда строка партнёра заблокирована (`select … for update`) — две записи сгорания одного пакета не пересекутся. */
export async function burnExpired(ex: Exec, partnerId: string): Promise<number> {
  const r = await q<{ id: string }>(ex, sql`insert into partner_limit_ledger (partner_id, kind, qty, pack_id, note)
    select p.partner_id, 'expire', -p.left, p.id, 'Сгорело ' || p.left || ' (пакет от ' || to_char(p.created_at at time zone 'Europe/Moscow', 'DD.MM.YYYY') || ')'
    from (${PACKS(sql`t.partner_id = ${partnerId}`)}) p where p.left > 0 and p.expires_at <= now()
    returning id`);
  return r.length;
}

/** То же с собственной транзакцией и блокировкой партнёра — для чтения остатка и таймера. */
export async function burnExpiredFor(partnerId: string): Promise<number> {
  return db().transaction(async (tx) => {
    await tx.execute(sql`select 1 from partners where id = ${partnerId} for update`);
    const n = await burnExpired(tx, partnerId);
    await queueNotices(tx, partnerId);
    return n;
  });
}

/** Таймер сигналов (раз в минуту): сгорание и письма «пакет сгорит» у всех партнёров, у кого есть что сжигать или о чём предупреждать. Сколько партнёров тронуто. */
export async function burnAll(): Promise<number> {
  const ids = await rows<{ partner_id: string }>(sql`select distinct p.partner_id from (${PACKS(sql`true`)}) p
    where p.left > 0 and p.expires_at <= now() + make_interval(days => ${WARN_DAYS}::int)`);
  for (const x of ids) await burnExpiredFor(x.partner_id);
  return ids.length;
}

/** Предупреждение: пакет, у которого до сгорания ≤ 30 дней и что-то осталось, — одна строка очереди писем (уникальный `pack_id`). Сколько новых. */
export async function queueNotices(ex: Exec, partnerId: string): Promise<number> {
  const r = await q<{ id: string }>(ex, sql`insert into partner_limit_notice (partner_id, pack_id, qty, expires_at)
    select p.partner_id, p.id, p.left, p.expires_at from (${PACKS(sql`t.partner_id = ${partnerId}`)}) p
    where p.left > 0 and p.expires_at > now() and p.expires_at <= now() + make_interval(days => ${WARN_DAYS}::int)
    on conflict (pack_id) do nothing returning id`);
  return r.length;
}

export type PackLeft = { id: number; kind: "test" | "paid" | "comp"; qty: number; price: number | null; at: string; expiresAt: string; left: number; burned: number };

/** Пакеты партнёра для кабинета: размер, цена, остаток, срок, сколько сгорело — старые (ближайшее сгорание) первыми. Сначала дописывает сгорание, чтобы остаток не врал. */
export async function packsOf(partnerId: string): Promise<PackLeft[]> {
  await burnExpiredFor(partnerId);
  const r = await rows<{ id: string; kind: PackLeft["kind"]; qty: number; price: string | null; at: string; exp: string; left: number; burned: number }>(sql`
    select p.id, p.kind, p.qty, p.price_rub as price, to_char(p.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at,
      to_char(p.expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as exp, p.left,
      coalesce((select -sum(c.qty) from partner_limit_ledger c where c.pack_id = p.id and c.kind = 'expire'), 0)::int as burned
    from (${PACKS(sql`t.partner_id = ${partnerId}`)}) p order by p.expires_at, p.id`);
  return r.map((x) => ({ id: Number(x.id), kind: x.kind, qty: x.qty, price: x.price === null ? null : Number(x.price), at: x.at, expiresAt: x.exp, left: x.left, burned: x.burned }));
}

/** Ближайшее сгорание: пакет с остатком и самым ранним сроком. null — нечего сжигать. Чистая функция по `packsOf`. */
export function nearestExpiry(packs: PackLeft[], now = new Date()): { at: string; qty: number } | null {
  const alive = packs.filter((p) => p.left > 0 && new Date(p.expiresAt).getTime() > now.getTime()).sort((a, b) => a.expiresAt.localeCompare(b.expiresAt));
  if (!alive.length) return null;
  const at = alive[0]!.expiresAt;
  return { at, qty: alive.filter((p) => p.expiresAt === at).reduce((s, p) => s + p.left, 0) };
}

/** Ближайшее сгорание партнёра одним запросом (для ручки лимита API): пакет с остатком и самым ранним сроком; в `qty` — остатки всех пакетов с тем же сроком. */
export async function nextExpiry(partnerId: string): Promise<{ at: string; qty: number } | null> {
  const [r] = await rows<{ at: string; qty: number }>(sql`select to_char(e.expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at, e.qty from (
      select p.expires_at, sum(p.left)::int as qty from (${PACKS(sql`t.partner_id = ${partnerId}`)}) p
      where p.left > 0 and p.expires_at > now() group by p.expires_at order by p.expires_at limit 1) e`);
  return r ?? null;
}

/** Сколько дней до даты (целых, вверх): 30 — «ровно за 30 дней». */
export const daysTo = (iso: string, now = new Date()): number => Math.ceil((new Date(iso).getTime() - now.getTime()) / 86_400_000);

/** «ДД.ММ.ГГГГ» по Москве — как в строке журнала и письме. */
export const dateRu = (iso: string): string => new Intl.DateTimeFormat("ru-RU", { day: "2-digit", month: "2-digit", year: "numeric", timeZone: "Europe/Moscow" }).format(new Date(iso));
