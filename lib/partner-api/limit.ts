// Лимит генераций партнёра (план partner-api-01 v4 § «Лимит — как считается»): журнал `partner_limit_ledger`, остаток = сумма журнала.
// Резерв — в транзакции приёма с блокировкой строки партнёра: два одновременных запроса на последнюю генерацию → одно задание.
// Расчёт задания — ровно один на задание (уникальный индекс): charge, когда планировка получилась; refund — «не план» (решает Gemini на
// первом шаге, TG 4851 ❓306: не списываем) или наш сбой. Бесплатного срока нет (TG 4851): пополнения только «тест» и «оплачено».

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import PAKETY from "@/lib/partner-api/pakety.json";
import { settleSql } from "@/lib/partner-api/settle";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
type Exec = Pick<Tx, "execute">;

export const TEST_DEFAULT: number = PAKETY.test_default;
export const LOW_SHARE: number = PAKETY.low_share;

/** Цена за штуку по лестнице пакетов (руб.): ступень с наибольшим «от», не больше числа. */
export function packPrice(qty: number): number {
  if (!Number.isInteger(qty) || qty < 1) throw new Error("bad_qty");
  return [...PAKETY.ot].sort((a, b) => a.ot - b.ot).filter((s) => s.ot <= qty).at(-1)!.rub;
}

/** Переход остатка через порог 15 % последнего пополнения (было больше порога — стало не больше). Ровно одно письмо на пополнение. */
export function crossedLow(before: number, after: number, lastTopup: number, share = LOW_SHARE): boolean {
  if (lastTopup <= 0) return false;
  const edge = lastTopup * share;
  return before > edge && after <= edge;
}

const q = async <T>(ex: Exec, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];

const BALANCE = (partnerId: string) => sql`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${partnerId}`;
const LAST_TOPUP = (partnerId: string) => sql`select qty from partner_limit_ledger
  where partner_id = ${partnerId} and kind in ('test', 'paid') order by id desc limit 1`;

export type LimitView = { mode: "test" | "live"; remaining: number; total: number; reserved: number };

/** Остаток, всего пополнено, в резерве (принятые и ещё не рассчитанные). */
export async function limitView(partnerId: string): Promise<LimitView | null> {
  const [r] = await rows<{ mode: "test" | "live"; remaining: number; total: number; reserved: number }>(sql`
    select p.mode,
      coalesce((select sum(qty) from partner_limit_ledger l where l.partner_id = p.id), 0)::int as remaining,
      coalesce((select sum(qty) from partner_limit_ledger l where l.partner_id = p.id and kind in ('test', 'paid')), 0)::int as total,
      (select count(*) from partner_limit_ledger r where r.partner_id = p.id and r.kind = 'reserve'
        and not exists (select 1 from partner_limit_ledger s where s.job_id = r.job_id and s.kind in ('charge', 'refund')))::int as reserved
    from partners p where p.id = ${partnerId}`);
  return r ?? null;
}

export type Reserve = { ok: true; remaining: number; low: boolean } | { ok: false; error: "limit_exhausted" | "stopped" };

/** Резерв одной генерации под задание — внутри транзакции приёма (`tx`), строка партнёра блокируется до конца транзакции. */
export async function reserve(tx: Exec, partnerId: string, jobId: string): Promise<Reserve> {
  const [p] = await q<{ stopped: boolean }>(tx, sql`select stopped from partners where id = ${partnerId} for update`);
  if (!p || p.stopped) return { ok: false, error: "stopped" };
  const before = (await q<{ n: number }>(tx, BALANCE(partnerId)))[0]!.n;
  if (before < 1) return { ok: false, error: "limit_exhausted" };
  await tx.execute(sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partnerId}, 'reserve', -1, ${jobId})`);
  const last = (await q<{ qty: number }>(tx, LAST_TOPUP(partnerId)))[0]?.qty ?? 0;
  return { ok: true, remaining: before - 1, low: crossedLow(before, before - 1, last) };
}

/** Пополнение (кабинет админа / консоль владельца): тест или оплаченное, цена за штуку — по пакету, если не задана. */
export async function topup(partnerId: string, kind: "test" | "paid", qty: number, priceRub?: number, note?: string): Promise<number> {
  if (!Number.isInteger(qty) || qty < 1) throw new Error("bad_qty");
  const price = kind === "paid" ? (priceRub ?? packPrice(qty)) : null;
  await db().execute(sql`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, note)
    values (${partnerId}, ${kind}, ${qty}, ${price}, ${note ?? null})`);
  return (await rows<{ n: number }>(BALANCE(partnerId)))[0]!.n;
}

/** Сверка: все завершённые задания партнёров без расчёта — рассчитать (страховка на случай, если расчёт при смене статуса не дошёл). */
export async function settleAll(): Promise<number> {
  const r = await rows<{ job_id: string }>(sql`${settleSql(sql`select r.job_id from partner_limit_ledger r where r.kind = 'reserve'
    and not exists (select 1 from partner_limit_ledger s where s.job_id = r.job_id and s.kind in ('charge', 'refund'))`)} returning job_id`);
  return r.length;
}
