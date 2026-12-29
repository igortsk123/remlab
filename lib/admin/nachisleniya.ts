// «Начисления» в «Админ» (Z134 «Дизайн», макеты r7 № 2, 3, 5): «Оплата пришла» по счёту, корректировка с причиной, остановить/вернуть доступ, список счетов.
// Журнал `partner_limit_ledger` только дописывается: оплата — строка `paid` (+N по счёту), исправление — строка `adjust` («Корректировка», причина обязательна).
// Каждое действие — в `admin_audit_log`. Строка партнёра блокируется на время операции, поэтому двойной клик даёт одно действие.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { topup } from "@/lib/partner-api/limit";
import { rows } from "@/lib/trial/sql";
import { ADJUST_MAX, REASON_MAX, REASON_MIN, ruDay } from "@/lib/lk/ledger-view";
import { auditInsert } from "@/lib/admin/audit";
import { dailyOver, notifyBig } from "@/lib/admin/dengi";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];
const audit = (action: string, partnerId: string, detail: Record<string, unknown>, actor: string) => auditInsert(action, partnerId, detail, actor);

/** Сегодня по Москве, ГГГГ-ММ-ДД (дата «оплата пришла» не может быть в будущем). */
export const todayMsk = (now = new Date()): string => new Intl.DateTimeFormat("en-CA", { timeZone: "Europe/Moscow" }).format(now);

const realDay = (d: string): boolean => /^\d{4}-\d{2}-\d{2}$/.test(d) && new Date(`${d}T00:00:00Z`).toISOString().slice(0, 10) === d;
const clean = (v: unknown, max: number): string => (typeof v === "string" ? v.replace(/\s+/g, " ").trim().slice(0, max + 1) : "");

/** `daily_limit` — суточный потолок ручных начислений (`lib/admin/porogi.json`), `used`/`max` — сколько уже и какой потолок. */
export type NachFail = { ok: false; error: "not_found" | "invoice_not_found" | "invoice_used" | "bad_date" | "bad_pay_no" | "bad_qty" | "bad_reason" | "below_zero" | "bad_state" | "daily_limit"; used?: number; max?: number };

export type PaidOk = { ok: true; qty: number; balance: number; invoiceNo: string };

/** «Оплата пришла»: зачесть счёт партнёра — +N планировок по цене счёта, дата и № платёжки в журнал. Зачесть можно и счёт, который заменили новым (партнёр оплатил старый).
 *  Счёт обязателен (нет `invoiceId` или счёт не найден — отказ): «оплачено» без найденного неоплаченного счёта не бывает. `actor` — кто сделал (маска телефона входа). */
export async function markPaid(partnerId: string, invoiceId: unknown, paidOn: unknown, payNoIn: unknown, actor: string, today = todayMsk()): Promise<PaidOk | NachFail> {
  if (!actor) throw new Error("markPaid: нужен actor — кто сделал");
  const day = typeof paidOn === "string" ? paidOn.trim() : "";
  if (!realDay(day) || day > today) return { ok: false, error: "bad_date" };
  const payNo = clean(payNoIn, 40);
  if (payNo.length < 1 || payNo.length > 40) return { ok: false, error: "bad_pay_no" };
  const id = typeof invoiceId === "number" && Number.isSafeInteger(invoiceId) ? invoiceId : -1;
  let big: { partner: string; qty: number } | null = null;
  const res = await db().transaction(async (tx): Promise<PaidOk | NachFail> => {
    const [p] = await q<{ id: string; name: string }>(tx, sql`select id, name from partners where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    const [r] = await q<{ invoice_no: string; qty: number; unit_rub: number; topup_ledger_id: string | null; invoice_date: string | null }>(tx, sql`
      select invoice_no, qty, unit_rub, topup_ledger_id, to_char(invoice_date, 'YYYY-MM-DD') as invoice_date from partner_topup_requests
      where id = ${id} and partner_id = ${partnerId} and invoice_no is not null for update`);
    if (!r) return { ok: false, error: "invoice_not_found" };
    if (r.topup_ledger_id !== null) return { ok: false, error: "invoice_used" };
    if (r.invoice_date && day < r.invoice_date) return { ok: false, error: "bad_date" };
    const note = `по счёту № ${r.invoice_no}, платёжка № ${payNo} от ${ruDay(day)}, +${r.qty}`;
    const balance = await topup(partnerId, "paid", r.qty, r.unit_rub, note, tx);
    const [l] = await q<{ id: string }>(tx, sql`select max(id)::text as id from partner_limit_ledger where partner_id = ${partnerId} and kind = 'paid'`);
    await tx.execute(sql`update partner_topup_requests set status = 'done', closed_at = coalesce(closed_at, now()), topup_ledger_id = ${l!.id}::bigint,
      paid_on = ${day}::date, pay_no = ${payNo} where id = ${id}`);
    await tx.execute(sql`update partners set mode = 'live' where id = ${partnerId}`);   // платное — боевой режим (как в окне «Пакет»)
    await tx.execute(audit("partner.paid", partnerId, { invoiceId: id, invoiceNo: r.invoice_no, qty: r.qty, payNo, paidOn: day }, actor));
    big = { partner: p.name, qty: r.qty };
    return { ok: true, qty: r.qty, balance, invoiceNo: r.invoice_no };
  });
  const b = big as { partner: string; qty: number } | null;
  if (res.ok && b) notifyBig({ actor, what: "пакет", partner: b.partner, qty: b.qty, note: `оплата по счёту № ${res.invoiceNo}` });
  return res;
}

export type AdjustOk = { ok: true; qty: number; balance: number; /** повтор уже записанной корректировки: вторая строка не добавлена */ replayed?: true };

/** Окно повтора без ключа: те же ± N и причина от того же сотрудника за последние секунды — это второе нажатие, а не новая корректировка (Z177 n34, d1: два запроса — двойное начисление). */
export const ADJUST_REPLAY_SEC = 20;
/** Ключ повтора окна «Корректировка»: свой на каждое открытие окна; тот же ключ — та же корректировка, как бы ни повторили запрос. */
export const ADJUST_KEY_RE = /^[A-Za-z0-9_-]{8,64}$/;

/** «Корректировка»: новая строка ± N с причиной; прежние строки не меняются. Остаток не уходит ниже нуля. */
export async function addAdjust(partnerId: string, qtyIn: unknown, reasonIn: unknown, actor: string, keyIn?: unknown): Promise<AdjustOk | NachFail> {
  if (!actor) throw new Error("addAdjust: нужен actor — кто сделал");
  if (typeof qtyIn !== "number" || !Number.isInteger(qtyIn) || qtyIn === 0 || Math.abs(qtyIn) > ADJUST_MAX) return { ok: false, error: "bad_qty" };
  const reason = clean(reasonIn, REASON_MAX);
  if (reason.length < REASON_MIN || reason.length > REASON_MAX) return { ok: false, error: "bad_reason" };
  const key = typeof keyIn === "string" && ADJUST_KEY_RE.test(keyIn) ? keyIn : null;
  let name = "";
  const res = await db().transaction(async (tx): Promise<AdjustOk | NachFail> => {
    const [p] = await q<{ id: string; name: string }>(tx, sql`select id, name from partners where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    const [b] = await q<{ n: number }>(tx, sql`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${partnerId}`);
    // Повтор: строка партнёра заперта, поэтому два одновременных запроса идут по очереди — второй видит запись первого в журнале действий и ничего не добавляет.
    // Повтор — это (а) тот же ключ окна в любое время, либо (б) те же ± N, причина и сотрудник за ADJUST_REPLAY_SEC секунд — и со строками С ключом, и БЕЗ него,
    // в любом порядке (d1 03:02: запрос с ключом, сразу за ним тот же без ключа — это один и тот же клик). Осознанная вторая такая же корректировка — после окна или с другой причиной.
    const [again] = await q<{ qty: number }>(tx, sql`select (detail->>'qty')::int as qty from admin_audit_log where action = 'partner.adjust' and partner_id = ${partnerId}
      and (${key}::text is not null and detail->>'key' = ${key}
        or actor = ${actor} and (detail->>'qty')::int = ${qtyIn} and detail->>'reason' = ${reason} and at > now() - make_interval(secs => ${ADJUST_REPLAY_SEC}::int))
      order by id desc limit 1`);
    if (again) return { ok: true, qty: again.qty, balance: b!.n, replayed: true };
    if (b!.n + qtyIn < 0) return { ok: false, error: "below_zero" };
    // Суточный потолок ручных начислений (Z130, находка 1): корректировка вверх считается вместе с «тестом» и «компенсацией»; вниз потолок не трогает
    const over = await dailyOver(tx, qtyIn);
    if (over) return { ok: false, error: "daily_limit", used: over.used, max: over.max };
    await tx.execute(sql`insert into partner_limit_ledger (partner_id, kind, qty, note) values (${partnerId}, 'adjust', ${qtyIn}, ${reason})`);
    await tx.execute(audit("partner.adjust", partnerId, key !== null ? { qty: qtyIn, reason, key } : { qty: qtyIn, reason }, actor));
    name = p.name;
    return { ok: true, qty: qtyIn, balance: b!.n + qtyIn };
  });
  if (res.ok && !res.replayed) notifyBig({ actor, what: "корректировка", partner: name, qty: qtyIn, note: `Причина: ${reason}` });
  return res;
}

export type AccessOk = { ok: true; stopped: boolean; changed: boolean };

/** Остановить доступ (причина обязательна) или вернуть. Остановленный не входит в кабинет и не принимает новые планировки; готовое по API читает до конца срока,
 *  туры покупателей остаются (решение владельца ❓9). Повтор того же состояния — без изменений и без записи. */
export async function setAccess(partnerId: string, stopped: unknown, reasonIn: unknown, actor: string): Promise<AccessOk | NachFail> {
  if (!actor) throw new Error("setAccess: нужен actor — кто сделал");
  if (typeof stopped !== "boolean") return { ok: false, error: "bad_state" };
  const reason = clean(reasonIn, REASON_MAX);
  if (stopped && (reason.length < REASON_MIN || reason.length > REASON_MAX)) return { ok: false, error: "bad_reason" };
  return db().transaction(async (tx): Promise<AccessOk | NachFail> => {
    const [p] = await q<{ stopped: boolean }>(tx, sql`select stopped from partners where id = ${partnerId} for update`);
    if (!p) return { ok: false, error: "not_found" };
    if (p.stopped === stopped) return { ok: true, stopped, changed: false };
    await tx.execute(stopped
      ? sql`update partners set stopped = true, stop_reason = ${reason}, stopped_at = now() where id = ${partnerId}`
      : sql`update partners set stopped = false, stop_reason = null, stopped_at = null where id = ${partnerId}`);
    await tx.execute(audit(stopped ? "partner.stop" : "partner.resume", partnerId, stopped ? { reason } : {}, actor));
    return { ok: true, stopped, changed: true };
  });
}

export type Summary = {
  name: string; stopped: boolean; stopReason: string; mode: "test" | "live";
  /** «Остановлен 29.12: причина …» / «Возвращён 30.12 (был остановлен 29.12: причина …)» — из журнала `partner.stop`/`partner.resume` (Z177-n49); null — не останавливали. */
  accessNote: string | null;
  remaining: number; bought: number; /** Начислено всего (пакеты и ручные «+») — знаменатель «Остаток N из M». */ credited: number; /** Оплаченных по счетам планировок (без бесплатных тестов и компенсаций). */ paidQty: number; boughtRub: number; waiting: number; waitingQty: number;
  /** Счета, которые ещё можно зачесть (открытые и заменённые), новые сверху — для окна «Оплата пришла». */
  invoices: { id: number; nomer: string; qty: number; unit: number; sum: number; status: "open" | "cancelled"; at: string }[];
};

/** Строка карточки о доступе: остановлен — когда и почему; возвращён — когда и за что останавливали; иначе null. */
export function accessNote(stopped: boolean, stopReason: string | null, log: { action: string; d: string; reason: string | null }[]): string | null {
  const [last, prev] = log;
  if (stopped) {
    const why = stopReason || (last?.action === "partner.stop" ? last.reason : null);
    const when = last?.action === "partner.stop" ? ` ${last.d}` : "";
    return `Остановлен${when}${why ? `: причина ${why}` : ""}`;
  }
  if (last?.action !== "partner.resume") return null;
  return `Возвращён ${last.d}${prev?.action === "partner.stop" ? ` (был остановлен ${prev.d}${prev.reason ? `: причина ${prev.reason}` : ""})` : ""}`;
}

export async function summaryOf(partnerId: string): Promise<Summary | null> {
  const [p] = await rows<{ name: string; stopped: boolean; stop_reason: string | null; mode: "test" | "live" }>(sql`select name, stopped, stop_reason, mode from partners where id = ${partnerId}`);
  if (!p) return null;
  const [t] = await rows<{ remaining: number; bought: number; credited: number; paid: number; rub: number }>(sql`select coalesce(sum(qty), 0)::int as remaining,
      coalesce(sum(qty) filter (where kind in ('test', 'paid', 'comp')), 0)::int as bought,
      coalesce(sum(qty) filter (where kind in ('test', 'paid', 'comp') or (kind = 'adjust' and qty > 0)), 0)::int as credited,
      coalesce(sum(qty) filter (where kind = 'paid'), 0)::int as paid,
      coalesce(sum(qty * price_rub) filter (where kind = 'paid'), 0)::float8 as rub from partner_limit_ledger where partner_id = ${partnerId}`);
  const inv = await rows<{ id: string; invoice_no: string; qty: number; unit_rub: number; sum_rub: number; status: "open" | "cancelled"; at: string }>(sql`
    select id, invoice_no, qty, unit_rub, sum_rub, status, to_char(created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at
    from partner_topup_requests where partner_id = ${partnerId} and invoice_no is not null and topup_ledger_id is null and status in ('open', 'cancelled') order by id desc limit 10`);
  const acc = await rows<{ action: string; d: string; reason: string | null }>(sql`select action, to_char(at at time zone 'Europe/Moscow', 'DD.MM') as d, detail->>'reason' as reason
    from admin_audit_log where partner_id = ${partnerId} and action in ('partner.stop', 'partner.resume') order by at desc, id desc limit 2`);
  const open = inv.filter((i) => i.status === "open");
  return {
    name: p.name, stopped: p.stopped, stopReason: p.stop_reason ?? "", mode: p.mode, accessNote: accessNote(p.stopped, p.stop_reason, acc),
    remaining: t?.remaining ?? 0, bought: t?.bought ?? 0, credited: t?.credited ?? 0, paidQty: t?.paid ?? 0, boughtRub: Math.round(t?.rub ?? 0),
    waiting: open.length, waitingQty: open.reduce((s, i) => s + i.qty, 0),
    invoices: inv.map((i) => ({ id: Number(i.id), nomer: i.invoice_no, qty: i.qty, unit: i.unit_rub, sum: i.sum_rub, status: i.status, at: i.at })),
  };
}

export type InvoiceFilter = "open" | "paid" | "all";
export type InvoiceRow = {
  id: number; partnerId: string; partnerName: string; nomer: string; qty: number; unit: number; sum: number; at: string;
  state: "open" | "paid" | "replaced"; replacedBy: string | null; paidOn: string | null; payNo: string | null;
  /** Когда последний раз скачали УПД по этому счёту (Z139); null — ни разу. */
  updAt: string | null;
  /** Счёт выставил администратор («Админ → Счета → Выставить счёт», Z177-n49): у такого счёта нет сотрудника кабинета (staff_id пуст). */
  byAdmin: boolean;
};
export type InvoicesResult = { items: InvoiceRow[]; counts: Record<InvoiceFilter, number> };

/** Раздел «Счета»: кто что заказал и что оплачено. «Заменён № N» — партнёр выставил новый счёт, старый закрылся сам (его всё равно можно зачесть из окна партнёра). */
/** `partnerId` — только счета этого партнёра (фильтр в SQL; вкладка «Счета» на странице партнёра, Z177-n54в); счётчики тоже по нему. Нет партнёра — пусто. */
export async function listInvoices(filter: InvoiceFilter, partnerId: string | null = null): Promise<InvoicesResult> {
  const all = await rows<{ id: string; partner_id: string; name: string; invoice_no: string; qty: number; unit_rub: number; sum_rub: number; status: string; ledger: string | null;
    at: string; paid_on: string | null; pay_no: string | null; replaced_by: string | null; upd_at: string | null; by_admin: boolean }>(sql`
    select r.id, r.partner_id, p.name, r.invoice_no, r.qty, r.unit_rub, r.sum_rub, r.status, r.topup_ledger_id::text as ledger, (r.staff_id is null) as by_admin,
      to_char(r.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at, to_char(r.paid_on, 'YYYY-MM-DD') as paid_on, r.pay_no,
      (select n.invoice_no from partner_topup_requests n where n.partner_id = r.partner_id and n.id > r.id and n.invoice_no is not null order by n.id limit 1) as replaced_by,
      (select to_char(max(e.exported_at) at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') from partner_upd_exports e where e.topup_id = r.id) as upd_at
    from partner_topup_requests r join partners p on p.id = r.partner_id where r.invoice_no is not null and (${partnerId}::text is null or r.partner_id = ${partnerId}) order by r.id desc limit 500`);
  const items = all.map((x): InvoiceRow => ({
    id: Number(x.id), partnerId: x.partner_id, partnerName: x.name, nomer: x.invoice_no, qty: x.qty, unit: x.unit_rub, sum: x.sum_rub, at: x.at,
    state: x.ledger !== null ? "paid" : x.status === "open" ? "open" : "replaced",
    replacedBy: x.ledger === null && x.status !== "open" ? x.replaced_by : null, paidOn: x.paid_on, payNo: x.pay_no, updAt: x.upd_at, byAdmin: x.by_admin === true,
  }));
  const counts: Record<InvoiceFilter, number> = { open: items.filter((i) => i.state === "open").length, paid: items.filter((i) => i.state === "paid").length, all: items.length };
  return { items: items.filter((i) => (filter === "all" ? true : filter === "paid" ? i.state === "paid" : i.state === "open")), counts };
}
