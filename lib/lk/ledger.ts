// Журнал начислений партнёра (`partner_limit_ledger`) для экранов «История» (партнёр, по своей сессии) и «Начисления» (админ).
// Остаток после строки — сумма всех строк до неё (окно по номеру), поэтому он сходится с остатком на экране «Лимит». Строки `charge` (ноль) не показываем.
// Только чтение; запись — `lib/admin/nachisleniya.ts` (оплата, корректировка).

import { sql, type SQL } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { shortId } from "@/lib/lk/plans-view";
import { ruDay, rubles, type LedgerFilter, type LedgerKind, type LedgerQuery, type LedgerResult, type LedgerRow } from "@/lib/lk/ledger-view";

type Raw = {
  id: string; kind: LedgerKind; qty: number; note: string | null; job_id: string | null; at: string; balance: number; total: number;
  partner_ref: string | null; partner_label: string | null; job_status?: string | null; job_error?: string | null; invoice_no: string | null; sum_rub: number | null; pay_no: string | null; paid_on: string | null;
};

const FILTER_SQL: Record<LedgerFilter, SQL | null> = {
  all: null,
  buy: sql`(l.kind in ('test', 'paid', 'comp') or (l.kind = 'adjust' and l.qty > 0))`,
  use: sql`(l.kind in ('reserve', 'extend', 'expire') or (l.kind = 'adjust' and l.qty < 0))`,
  refund: sql`l.kind = 'refund'`,
};

const fromCabinet = (ref: string | null): boolean => (ref ?? "").startsWith("lk-");

/** Почему вернули планировку — по итогу задания (Z152-n2, директор 28.12: «не план» только когда это правда). `done` + `no_furniture` — тур отдан, но без мебели (Z152, владелец TG 6329 ❓42). */
export function refundWhy(status: string | null | undefined, code: string | null | undefined): { title: string; sub: string } {
  if (status === "done" && code === "no_furniture") return { title: "тур без мебели — возврат", sub: "Тур вам отдан, но мебель в нём не получилась, поэтому планировка возвращена" };
  if (code === "not_plan" || code === "no_plan") return { title: "не план — возврат", sub: "На файле нет планировки квартиры" };
  if (status === "expired") return { title: "срок задания вышел — возврат", sub: "Задание не успели выполнить, планировка возвращена" };
  if (status === "cancelled") return { title: "задание отменено — возврат", sub: "" };
  return { title: "не получилось — возврат", sub: "Планировка возвращена: файл не удалось обработать или у нас сбой" };
}

/** Слова строки. Партнёру — «что» и подробности; админу к ним добавляются «Основание» и «Кто». */
export function describe(x: Raw): Pick<LedgerRow, "title" | "label" | "sub" | "who" | "basis"> {
  const short = x.job_id ? shortId(x.job_id) : "";
  const mine = x.partner_label || (fromCabinet(x.partner_ref) ? "" : x.partner_ref ?? "");
  const plan = mine ? `${short} · ${mine}` : short;
  switch (x.kind) {
    case "test": return { title: "Тестовый пакет выдан", label: "Выдан пакет", sub: "", who: "Владелец", basis: "Тестовый пакет" };
    case "paid":
      return x.invoice_no
        ? {
            title: `Оплата по счёту № ${x.invoice_no}${x.sum_rub !== null ? ` · ${rubles(x.sum_rub)}` : ""}`,
            label: "Оплата",
            sub: x.pay_no ? `платёжка № ${x.pay_no}${x.paid_on ? ` от ${ruDay(x.paid_on)}` : ""}, зачислено` : "зачислено",
            who: "Владелец",
            basis: `Счёт № ${x.invoice_no}${x.pay_no ? ` · платёжка № ${x.pay_no}` : ""}`,
          }
        : { title: "Платный пакет выдан", label: "Выдан пакет", sub: "", who: "Владелец", basis: "Платный пакет" };
    case "comp": return { title: "Компенсация по претензии", label: "Компенсация", sub: "", who: "Владелец", basis: "по претензии" };
    case "adjust": return { title: "Корректировка", label: "Корректировка", sub: x.note ?? "", who: "Владелец", basis: x.note ?? "" };
    case "reserve": return { title: `Планировка ${plan}`, label: "Списание", sub: "", who: fromCabinet(x.partner_ref) ? "Кабинет" : "API", basis: plan };
    case "refund": { const why = refundWhy(x.job_status, x.job_error); return { title: `Планировка ${short} · ${why.title}`, label: "Возврат", sub: why.sub, who: "система", basis: `${plan} · возврат` }; }
    // Сгорание пакета (Z134, п. 2.5.1): строку пишет код `partner-api/srok.ts`, в `note` уже «Сгорело N (пакет от ДД.ММ.ГГГГ)»; задания у строки нет, остаток «после» сходится (минус входит в сумму).
    case "expire": return { title: x.note || `Сгорело ${Math.abs(x.qty)}`, label: "Сгорание", sub: "срок пакета истёк", who: "система", basis: "срок пакета истёк" };
    case "extend": return { title: `Продление тура ${plan}`, label: "Продление", sub: "на 365 дней", who: "Партнёр", basis: plan };
  }
}

export async function ledgerOf(partnerId: string, q: LedgerQuery): Promise<LedgerResult> {
  const cond: SQL[] = [];
  const f = FILTER_SQL[q.filter];
  if (f) cond.push(f);
  if (q.month) cond.push(sql`to_char(l.created_at at time zone 'Europe/Moscow', 'YYYY-MM') = ${q.month}`);
  const where = cond.length ? sql`where ${sql.join(cond, sql` and `)}` : sql``;
  const [list, months, now] = await Promise.all([
    rows<Raw>(sql`
      with l as (select id, kind, qty, note, job_id, created_at, (sum(qty) over (order by id))::int as balance
        from partner_limit_ledger where partner_id = ${partnerId} and kind <> 'charge')
      select l.id::text as id, l.kind, l.qty, l.note, l.job_id, l.balance, count(*) over ()::int as total,
        to_char(l.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as at,
        j.partner_ref, j.partner_label, j.status as job_status, j.error_code as job_error, r.invoice_no, r.sum_rub, r.pay_no, to_char(r.paid_on, 'YYYY-MM-DD') as paid_on
      from l left join trial_jobs j on j.id = l.job_id
        left join partner_topup_requests r on r.topup_ledger_id = l.id and l.kind = 'paid'
      ${where} order by l.id desc limit ${q.limit}`),
    rows<{ m: string }>(sql`select distinct to_char(created_at at time zone 'Europe/Moscow', 'YYYY-MM') as m from partner_limit_ledger
      where partner_id = ${partnerId} and kind <> 'charge' order by m desc`),
    rows<{ n: number }>(sql`select coalesce(sum(qty), 0)::int as n from partner_limit_ledger where partner_id = ${partnerId}`),
  ]);
  return {
    rows: list.map((x): LedgerRow => ({ id: Number(x.id), at: x.at, kind: x.kind, qty: x.qty, balance: x.balance, ...describe(x) })),
    total: list[0]?.total ?? 0,
    months: months.map((m) => m.m),
    balance: now[0]?.n ?? 0,
  };
}
