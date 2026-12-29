// Лимит генераций партнёра (план partner-api-01 v4 § «Лимит — как считается»): журнал `partner_limit_ledger`, остаток = сумма журнала.
// Резерв — в транзакции приёма с блокировкой строки партнёра: два одновременных запроса на последнюю генерацию → одно задание.
// Расчёт задания — ровно один на задание (уникальный индекс): charge, когда планировка получилась; refund — «не план» (решает Gemini на
// первом шаге, TG 4851 ❓306: не списываем) или наш сбой. Бесплатного срока нет (TG 4851): пополнения только «тест» и «оплачено».

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { partnerTourDays } from "@/lib/trial/config";
import PAKETY from "@/lib/partner-api/pakety.json";
import { unitPrice } from "@/lib/admin/partners-view";
import { EVENT_ID, planEventsSql, settleSql } from "@/lib/partner-api/settle";
import { DAY_MS, mskDayStart } from "@/lib/partner-api/daily-cap";
import { UNUSUAL_PER_DAY } from "@/lib/partner-api/predely";
import { burnExpired, burnExpiredFor, nextExpiry } from "@/lib/partner-api/srok";
import { paceEvent, PACE_WINDOW_DAYS, type PaceEvent } from "@/lib/partner-api/pace";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
type Exec = Pick<Tx, "execute">;

export const TEST_DEFAULT: number = PAKETY.test_default;
export const LOW_SHARE: number = PAKETY.low_share;

/** Цена за штуку по лестнице пакетов (руб.) для пакета в `qty` штук: ступень с наибольшим «от», не больше числа. Правило одно на кабинет, окно «Админ» и журнал — `unitPrice` (п. 2.1 договора). */
export function packPrice(qty: number): number {
  if (!Number.isInteger(qty) || qty < 1) throw new Error("bad_qty");
  return unitPrice(qty);
}

/** Виды пополнения журнала в SQL: тест, оплачено по счёту, компенсация по претензии — всё это входит в размер пакета и остаток. */
export const TOPUP_KINDS = sql.raw("('test', 'paid', 'comp')");
/** «Начислено всего» — знаменатель «осталось N из M» на экранах: пополнения и ручные «+» владельца (`adjust` > 0, «Начисления»).
 *  Без «+» остаток больше размера: «73 осталось из 70» (Z177-n54ж в Админе, Z177-n56л в ЛК). Строка журнала без псевдонима — для запросов по одной таблице. */
export const NACHISLENO = sql.raw("(kind in ('test', 'paid', 'comp') or (kind = 'adjust' and qty > 0))");
/** Пополнения, от последнего из которых считается порог письма «15 %»: компенсация (малая добавка по претензии) порога не двигает. */
export const PACKAGE_KINDS = sql.raw("('test', 'paid')");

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

export type LimitView = { mode: "test" | "live"; remaining: number; total: number; reserved: number; nextExpiry: { at: string; qty: number } | null };

/** Остаток, всего пополнено (с ручными «+» владельца — иначе остаток больше «всего», NACHISLENO), в резерве (принятые и ещё не рассчитанные), ближайшее сгорание (срок пакета 12 месяцев, `srok.ts`). */
export async function limitView(partnerId: string): Promise<LimitView | null> {
  await burnExpiredFor(partnerId);   // срок пакета 12 мес: сгоревшее в остаток не входит (srok.ts)
  const [r] = await rows<{ mode: "test" | "live"; remaining: number; total: number; reserved: number }>(sql`
    select p.mode,
      coalesce((select sum(qty) from partner_limit_ledger l where l.partner_id = p.id), 0)::int as remaining,
      coalesce((select sum(qty) from partner_limit_ledger l where l.partner_id = p.id and ${NACHISLENO}), 0)::int as total,
      (select count(*) from partner_limit_ledger r where r.partner_id = p.id and r.kind = 'reserve'
        and not exists (select 1 from partner_limit_ledger s where s.job_id = r.job_id and s.kind in ('charge', 'refund')))::int as reserved
    from partners p where p.id = ${partnerId}`);
  return r ? { ...r, nextExpiry: await nextExpiry(partnerId) } : null;
}

// Колонка автора в журнале (миграция 096): проверяем один раз за жизнь процесса; нет — приём lk/try и продление с автором отказывают 503 not_migrated.
let ledgerStaff: Promise<boolean> | null = null;
export function hasLedgerStaff(): Promise<boolean> {
  ledgerStaff ??= rows<{ n: number }>(sql`select count(*)::int as n from information_schema.columns where table_name = 'partner_limit_ledger' and column_name = 'staff_id'`)
    .then((r) => (r[0]?.n ?? 0) === 1, () => false);
  return ledgerStaff;
}
/** Только для тестов: забыть кэш. */
export const resetLedgerStaff = (): void => { ledgerStaff = null; };

export type Reserve = { ok: true; remaining: number; low: boolean } | { ok: false; error: "limit_exhausted" | "stopped" };

/** Резерв одной генерации под задание — внутри транзакции приёма (`tx`), строка партнёра блокируется до конца транзакции. */
export async function reserve(tx: Exec, partnerId: string, jobId: string, staffId?: number | null): Promise<Reserve> {
  const [p] = await q<{ stopped: boolean }>(tx, sql`select stopped from partners where id = ${partnerId} for update`);
  if (!p || p.stopped) return { ok: false, error: "stopped" };
  await burnExpired(tx, partnerId);   // срок вышел — пакет сгорел новой строкой до проверки остатка
  const before = (await q<{ n: number }>(tx, BALANCE(partnerId)))[0]!.n;
  if (before < 1) return { ok: false, error: "limit_exhausted" };
  // из какого пакета списано (ближайшее сгорание первым) — ставит триггер журнала `partner_limit_ledger_srok` (084), правило одно на все записи
  if (staffId === undefined) await tx.execute(sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id) values (${partnerId}, 'reserve', -1, ${jobId})`);
  else await tx.execute(sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id, staff_id) values (${partnerId}, 'reserve', -1, ${jobId}, ${staffId})`);   // автор: сотрудник или null (ключ API)
  const low = await lowEvents(tx, partnerId, jobId, before, true);
  return { ok: true, remaining: before - 1, low };
}

/** Окно повтора продления (Z130 №4): второй такой же запрос на тот же тур за столько секунд — тот же ответ, вторая планировка не списывается. */
export const EXTEND_REPLAY_SEC = 120;

export type ExtendResult =
  | { ok: true; expiresAt: string; remaining: number; days: number; replayed?: true }
  | { ok: false; error: "not_found" | "not_done" | "limit_exhausted" | "stopped" | "changed" | "not_migrated" };

/**
 * Продление тура на 365 дней (п. 3.4 договора; владелец 25.12, TG 5551): тур хранится 365 дней с готовности, ещё 365 — за 1 планировку из пакета.
 * Одна транзакция: блокировка партнёра и задания → остаток ≥ 1 → строка журнала `extend` (−1, на это задание) → срок задания + 365 дней от ТЕКУЩЕГО конца
 * (не от «сейчас»: продление заранее ничего не теряет). Только готовое, не снятое и ещё не просроченное задание; нет планировок — отказ без изменений.
 * `expectedUntil` — защита от двойного нажатия и повтора запроса: срок задания уже не тот, что человек видел, — `changed`, ничего не списано.
 * Срок необязателен (Z130 №4, контракт API не меняется). Повтор без срока: тот же `idemKey` (заголовок `Idempotency-Key`) или, без ключа, продление этого же
 * тура за последние `EXTEND_REPLAY_SEC` секунд — не списывает вторую планировку, отдаёт текущий срок (`replayed`).
 */
export async function extendTour(partnerId: string, jobId: string, expectedUntil?: string, idemKey?: string, staffId?: number | null): Promise<ExtendResult> {
  const days = partnerTourDays();
  if (staffId != null && !(await hasLedgerStaff())) return { ok: false, error: "not_migrated" };   // автор продления пишется в журнал (096); без колонки — отказ до списания
  return db().transaction(async (tx): Promise<ExtendResult> => {
    const [p] = await q<{ stopped: boolean }>(tx, sql`select stopped from partners where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    const [j] = await q<{ status: string; revoked: boolean; alive: boolean; same: boolean }>(tx, sql`
      select status, partner_revoked_at is not null as revoked, coalesce(result_expires_at > now(), false) as alive,
        ${expectedUntil === undefined ? sql`true` : sql`coalesce(date_trunc('second', result_expires_at) = date_trunc('second', ${expectedUntil}::timestamptz), false)`} as same
      from trial_jobs where id = ${jobId} and partner_id = ${partnerId} for update`);
    if (!j) return { ok: false, error: "not_found" };
    // повтор уже выполненного продления — под той же блокировкой партнёра, поэтому два одновременных запроса не пройдут оба
    const [again] = await q<{ until: string }>(tx, sql`
      select to_char(t.result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as until
      from partner_limit_ledger l join trial_jobs t on t.id = l.job_id
      where l.partner_id = ${partnerId} and l.kind = 'extend' and l.job_id = ${jobId}
        and ${idemKey !== undefined ? sql`l.idem_key = ${idemKey}`
          : expectedUntil === undefined ? sql`l.created_at > now() - make_interval(secs => ${EXTEND_REPLAY_SEC}::int)` : sql`false`}
      order by l.id desc limit 1`);
    if (again) return { ok: true, expiresAt: again.until, remaining: (await q<{ n: number }>(tx, BALANCE(partnerId)))[0]!.n, days, replayed: true };
    if (j.status !== "done" || j.revoked || !j.alive) return { ok: false, error: "not_done" };
    if (!j.same) return { ok: false, error: "changed" };
    if (p.stopped) return { ok: false, error: "stopped" };
    await burnExpired(tx, partnerId);
    const before = (await q<{ n: number }>(tx, BALANCE(partnerId)))[0]!.n;
    if (before < 1) return { ok: false, error: "limit_exhausted" };
    const note = `продление тура на ${days} дн.`;
    if (staffId != null) await tx.execute(sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id, note, idem_key, staff_id) values (${partnerId}, 'extend', -1, ${jobId}, ${note}, ${idemKey ?? null}, ${staffId})`);
    else await tx.execute(sql`insert into partner_limit_ledger (partner_id, kind, qty, job_id, note, idem_key) values (${partnerId}, 'extend', -1, ${jobId}, ${note}, ${idemKey ?? null})`);
    const [u] = await q<{ until: string }>(tx, sql`update trial_jobs set result_expires_at = result_expires_at + make_interval(days => ${days}::int),
        expires_at = coalesce(expires_at, result_expires_at) + make_interval(days => ${days}::int)
      where id = ${jobId} and partner_id = ${partnerId}
      returning to_char(result_expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as until`);
    await lowEvents(tx, partnerId, jobId, before);
    return { ok: true, expiresAt: u!.until, remaining: before - 1, days };
  });
}

/** Сообщения «мало» и «исчерпан» после списания одной планировки (`before` → `before − 1`): общее место для резерва и продления тура. */
async function lowEvents(tx: Exec, partnerId: string, jobId: string, before: number, newReserve = false): Promise<boolean> {
  const last = (await q<{ qty: number }>(tx, LAST_TOPUP(partnerId)))[0]?.qty ?? 0;
  // Уведомления «по темпу» (Приложение № 2, п. 9): средний расход за 30 дней; письмо, когда остатка хватит менее чем на 14 дней и менее чем на 3 дня; ноль — «истёк».
  const used = (await q<{ n: number }>(tx, sql`select count(*)::int as n from partner_limit_ledger where partner_id = ${partnerId} and kind = 'reserve'
    and created_at > now() - make_interval(days => ${PACE_WINDOW_DAYS})`))[0]!.n;
  // `newReserve`: строка резерва уже записана и входит в `used`; темп «до» — без неё (продление строк резерва не пишет — темп тот же)
  const pace = paceEvent(before, before - 1, used / PACE_WINDOW_DAYS, (newReserve ? used - 1 : used) / PACE_WINDOW_DAYS);
  if (pace) await tx.execute(limitEventSql(partnerId, jobId, "limit.low", before - 1, last, pace));
  if (before - 1 === 0) await tx.execute(limitEventSql(partnerId, jobId, "limit.exhausted", 0, last));
  return pace !== null;
}

/** Сообщение о лимите партнёру (вебхук и письмо — `limit-mail.ts`, П2) — в той же транзакции резерва. `limit.low` — по темпу: порог 14 или 3 дня (`thresholdDays`),
 *  одно на порог после последнего пополнения; `limit.exhausted` — одно на пополнение. Больше 2 писем в месяц не уходит — это решает отправка (`limit-mail.ts`). */
const limitEventSql = (partnerId: string, jobId: string, type: "limit.low" | "limit.exhausted", remaining: number, lastTopup: number, pace?: PaceEvent) => sql`
  insert into partner_webhook_outbox (event_id, partner_id, type, job_id, payload, mail_status)
  select ${EVENT_ID}, ${partnerId}, ${type}, ${jobId},
    jsonb_build_object('remaining', ${remaining}::int, 'lastTopup', ${lastTopup}::int) || ${pace ? sql`jsonb_build_object('thresholdDays', ${pace.threshold}::int, 'perDay', ${pace.perDay}::numeric)` : sql`'{}'::jsonb`}, 'pending'
  where not exists (select 1 from partner_webhook_outbox o where o.partner_id = ${partnerId} and o.type = ${type}
    and coalesce(o.payload->>'thresholdDays', '') = ${pace ? String(pace.threshold) : ''}
    and o.created_at >= coalesce((select max(created_at) from partner_limit_ledger t where t.partner_id = ${partnerId} and t.kind in ('test', 'paid')), '-infinity'))
  on conflict do nothing`;

/** Сколько заданий партнёр принял сегодня (сутки по Москве): резервы без возврата, не получившееся не считаем. Суточного потолка НЕТ (владелец 26.12, TG 6329: «ни в коем случае»; Z152-n2 снёс отказ 429 и письмо
 *  «80 % потолка»); единственный предел — остаток пакета. Число нужно только сигналу директору (`bigDaySignal`). Зовёт приём под блокировкой очереди, до резерва. */
export { mskDayStart };
export type DaySpent = { used: number; dayStart: Date };
export async function daySpent(tx: Exec, partnerId: string, now: Date): Promise<DaySpent> {
  const start = mskDayStart(now);
  const end = new Date(start.getTime() + DAY_MS);
  const [r] = await q<{ used: number }>(tx, sql`select (select count(*)::int from partner_limit_ledger r where r.partner_id = ${partnerId} and r.kind = 'reserve'
      and r.created_at >= ${start.toISOString()} and r.created_at < ${end.toISOString()}
      and not exists (select 1 from partner_limit_ledger f where f.job_id = r.job_id and f.kind = 'refund')) as used`);
  return { used: r?.used ?? 0, dayStart: start };
}

/** Z152-n2 (директор 28.12, ❓41): «партнёр за сутки принял больше N» — СИГНАЛ директору, не ограничение: приём идёт как шёл (потолка денег нет, владелец 26.12, TG 6329).
 *  N — `predely.json → unusualPerDay` (100). Строка в журнале «Админ» (`admin_audit_log`, `partner.big_day`) — одна на партнёра и сутки по Москве, плюс строка в журнале службы
 *  («ТРЕВОГА …»). Зовёт приём сразу после резерва, в той же транзакции; `usedToday` — принято сегодня вместе с этим заданием. Вернуло true — строку записали сейчас. */
export async function bigDaySignal(tx: Exec, partnerId: string, usedToday: number, dayStart: Date, threshold: number = UNUSUAL_PER_DAY): Promise<boolean> {
  if (usedToday <= threshold) return false;
  const r = await q<{ id: string }>(tx, sql`insert into admin_audit_log (action, partner_id, detail, actor)
    select 'partner.big_day', ${partnerId}, jsonb_build_object('usedToday', ${usedToday}::int, 'threshold', ${threshold}::int), 'система'
    where not exists (select 1 from admin_audit_log a where a.action = 'partner.big_day' and a.partner_id = ${partnerId} and a.at >= ${dayStart.toISOString()})
    returning id::text`);
  if (r.length > 0) console.warn(`[partner-api] ТРЕВОГА: партнёр ${partnerId} за сутки (по Москве) принял ${usedToday} планировок, порог ${threshold}; приём не ограничен, это только сигнал`);
  return r.length > 0;
}

/** Цена за штуку годна для `price_rub numeric(10, 2)`: больше нуля, в копейках, меньше 10⁸ (приёмка a1 З3). */
export const validPrice = (p: number): boolean => Number.isFinite(p) && p > 0 && p < 1e8 && Math.abs(p * 100 - Math.round(p * 100)) < 1e-6;

/** Пополнение (кабинет админа / консоль владельца): тест (без цены) или оплаченное, цена за штуку — по пакету, если не задана. `ex` — транзакция вызывающего (окно «Пакет партнёра» держит блокировку партнёра). */
export async function topup(partnerId: string, kind: "test" | "paid" | "comp", qty: number, priceRub?: number, note?: string, ex: Exec = db()): Promise<number> {
  if (!Number.isInteger(qty) || qty < 1) throw new Error("bad_qty");
  if (kind === "paid" && priceRub !== undefined && !validPrice(priceRub)) throw new Error("bad_price");
  const price = kind === "paid" ? (priceRub ?? packPrice(qty)) : null;
  await ex.execute(sql`insert into partner_limit_ledger (partner_id, kind, qty, price_rub, note)
    values (${partnerId}, ${kind}, ${qty}, ${price}, ${note ?? null})`);
  return (await q<{ n: number }>(ex, BALANCE(partnerId)))[0]!.n;
}

/** Сверка: все завершённые задания партнёров без расчёта — рассчитать (страховка на случай, если расчёт при смене статуса не дошёл,
 *  и для заданий, кончившихся, пока API был выключен). Зовёт таймер сигналов раз в минуту при включённом API
 *  (`app/api/internal/signals/flush`, приёмка a1 У1). Расчёт и сообщения итога — одной транзакцией: расчёт без `plan.*` не остаётся. */
export async function settleAll(): Promise<number> {
  return db().transaction(async (tx) => {
    const r = await q<{ job_id: string }>(tx, sql`${settleSql(sql`select r.job_id from partner_limit_ledger r where r.kind = 'reserve'
      and not exists (select 1 from partner_limit_ledger s where s.job_id = r.job_id and s.kind in ('charge', 'refund'))`)} returning job_id`);
    if (r.length) await tx.execute(planEventsSql(sql.join(r.map((x) => sql`${x.job_id}`), sql`, `)));   // сообщения итога — как при смене статуса
    return r.length;
  });
}
