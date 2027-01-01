// Запросы отчётов использования (Z177, зона З; kontrakt-z.md § 6–7). Источники: задания и стадии — `usage_jobs_v` (из `trial_jobs`), деньги — журнал лимита
// (через представление), действия — `usage_events`. Окно считается «когорта»: задания, СОЗДАННЫЕ в окне, и всё, что с ними случилось к сейчас.
// Определения — в § 7 контракта: опубликовано = есть tour.published и нет более позднего tour.revoked, тур жив; визит = пара (задание, sid) с buyer.open.

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { scopeWhere, testWhere, type Scope, type Win } from "@/lib/usage/scope";

export const MIN_DATA = 30;
export const FROM = sql`from usage_jobs_v v left join partners p on p.id = v.partner_id`;
/** Потолок строк в одном запросе визитов (отчёт владельца за 92 дня по всем компаниям не должен читать без границы). */
export const VISITS_CAP = 20_000;

export type JobFact = {
  id: string; partnerId: string | null; staffId: number | null; channel: string | null; status: string; createdAt: string; expiresAt: string | null;
  published: boolean; visits: number; rooms: number; shop: number; refunded: boolean; errorCode: string | null;
};
type JobRow = {
  id: string; partner_id: string | null; staff_id: number | null; channel: string | null; status: string; created_at: Date | string; result_expires_at: Date | string | null;
  partner_revoked_at: Date | string | null; error_code: string | null; refunds: number; live: boolean; visits: number; rooms: number; shop: number;
  pub_at: Date | string | null; rev_at: Date | string | null;
};
const t = (v: Date | string | null) => (v ? new Date(v).getTime() : 0);
const isoOf = (v: Date | string | null) => (v ? new Date(v).toISOString() : null);

/** Строка на задание окна: статус, автор, канал, опубликовано ли, визиты покупателей, открытые комнаты, переходы в магазин, возврат. */
export async function jobFacts(s: Scope, w: Win, limit = 5000): Promise<JobFact[]> {
  const r = await rows<JobRow>(sql`select v.job_id as id, v.partner_id, v.staff_id, v.channel, v.status, v.created_at, v.result_expires_at, v.partner_revoked_at, v.error_code, v.refunds,
      (v.status = 'done' and v.partner_revoked_at is null and v.result_expires_at > now()) as live,
      coalesce(ev.visits, 0) as visits, coalesce(ev.rooms, 0) as rooms, coalesce(ev.shop, 0) as shop, ev.pub_at, ev.rev_at
    ${FROM}
    left join lateral (select count(*) filter (where e.event = 'buyer.open')::int as visits, count(*) filter (where e.event = 'buyer.room_view')::int as rooms,
        count(*) filter (where e.event = 'shop.click')::int as shop, max(e.at) filter (where e.event = 'tour.published') as pub_at, max(e.at) filter (where e.event = 'tour.revoked') as rev_at
      from usage_events e where e.job_id = v.job_id) ev on true
    where ${scopeWhere(s, w)} order by v.created_at desc limit ${limit}`);
  return r.map((x) => ({
    id: x.id, partnerId: x.partner_id, staffId: x.staff_id, channel: x.channel, status: x.status, createdAt: new Date(x.created_at).toISOString(), expiresAt: isoOf(x.result_expires_at),
    published: x.live && !!x.pub_at && (!x.rev_at || t(x.rev_at) < t(x.pub_at)), visits: x.visits, rooms: x.rooms, shop: x.shop, refunded: x.refunds > 0, errorCode: x.error_code,
  }));
}

export type VisitFact = { jobId: string; n: number; activeSec: number | null };
/** Визиты покупателей по заданиям окна: порядковый номер визита по заданию (2 и дальше — повторное открытие) и активное время (максимум по пульсам). */
export async function visitFacts(s: Scope, w: Win, cap = VISITS_CAP): Promise<VisitFact[]> {
  const r = await rows<{ job_id: string; n: number; sec: number | null }>(sql`select o.job_id, row_number() over (partition by o.job_id order by o.at, o.id)::int as n,
      (select max((pu.meta->>'activeSec')::int) from usage_events pu where pu.job_id = o.job_id and pu.sid = o.sid and pu.event = 'buyer.pulse') as sec
    from usage_events o where o.event = 'buyer.open' and o.job_id in (select v.job_id ${FROM} where ${scopeWhere(s, w)}) order by o.at, o.id limit ${cap}`);
  return r.map((x) => ({ jobId: x.job_id, n: x.n, activeSec: x.sec }));
}

/** `replaces` — «заменили НА этот» (itemId события), `replacedAway` — «заменили ЭТОТ на другой» (поле from): два разных числа (план Астры № 3, § 2, правила подсчёта). */
export type ProductFact = { itemId: string; opens: number; clicks: number; replaces: number; replacedAway: number; hosts: string[] };
/** Товары: сколько раз открыты карточки, переходы в магазин (по домену), замены. Первые 20 по переходам. */
export async function productFacts(s: Scope, w: Win): Promise<ProductFact[]> {
  const r = await rows<{ item_id: string; opens: number; clicks: number; replaces: number; hosts: string[] | null }>(sql`select e.item_id,
      count(*) filter (where e.event = 'product.open')::int as opens, count(*) filter (where e.event = 'shop.click')::int as clicks,
      count(*) filter (where e.event = 'product.replace')::int as replaces,
      array_agg(distinct e.meta->>'host') filter (where e.meta->>'host' is not null) as hosts
    from usage_events e where e.item_id is not null and e.job_id in (select v.job_id ${FROM} where ${scopeWhere(s, w)})
    group by e.item_id order by clicks desc, opens desc, e.item_id limit 20`);
  const ids = r.map((x) => x.item_id);
  const away = ids.length ? await rows<{ item: string; n: number }>(sql`select e.meta->>'from' as item, count(*)::int as n from usage_events e
    where e.event = 'product.replace' and e.meta->>'from' in (${sql.join(ids.map((i) => sql`${i}`), sql`, `)}) and e.job_id in (select v.job_id ${FROM} where ${scopeWhere(s, w)}) group by 1`) : [];
  const awayOf = new Map(away.map((a) => [a.item, a.n]));
  return r.map((x) => ({ itemId: x.item_id, opens: x.opens, clicks: x.clicks, replaces: x.replaces, replacedAway: awayOf.get(x.item_id) ?? 0, hosts: x.hosts ?? [] }));
}

export type MoneyFact = { reserved: number; used: number; refunded: number; open: number };
/** Деньги окна — только из журнала лимита (через представление): резервов, расчётов, возвратов; open — резерв без расчёта и без возврата (задание в работе). */
export async function moneyFacts(s: Scope, w: Win): Promise<MoneyFact> {
  const [r] = await rows<{ reserved: number; used: number; refunded: number; open: number }>(sql`select coalesce(sum(v.reserves), 0)::int as reserved, coalesce(sum(v.charges), 0)::int as used,
      coalesce(sum(v.refunds), 0)::int as refunded, (count(*) filter (where v.reserves > 0 and v.charges = 0 and v.refunds = 0))::int as open
    ${FROM} where ${scopeWhere(s, w)}`);
  return r ?? { reserved: 0, used: 0, refunded: 0, open: 0 };
}

export type DayFact = { day: string; created: number; visits: number };
/** Последние 14 дней: созданных заданий (из `trial_jobs`) и визитов покупателей (из `usage_daily`). День — по часовому поясу `tz`. */
export async function dayFacts(s: Scope, now: Date, tz: string): Promise<DayFact[]> {
  const from = new Date(now.getTime() - 15 * 86_400_000);
  const w: Win = { from, to: new Date(now.getTime() + 86_400_000) };
  const created = await rows<{ day: string; n: number }>(sql`select to_char(v.created_at at time zone ${tz}, 'YYYY-MM-DD') as day, count(*)::int as n
    ${FROM} where ${scopeWhere(s, w)} group by 1`);
  const own = s.partnerId === undefined ? sql`true` : s.partnerId === null ? sql`d.partner_id = ''` : sql`d.partner_id = ${s.partnerId}`;
  const staff = s.staffId === undefined || s.staffId === null ? sql`true` : sql`d.staff_id = ${s.staffId}`;
  const tst = testWhere(s, sql`d.is_test`, sql`pm.mode`) ?? sql`true`;
  const visits = await rows<{ day: string; n: number }>(sql`select to_char(d.day, 'YYYY-MM-DD') as day, sum(d.n)::int as n from usage_daily d
    left join partners pm on pm.id = d.partner_id
    where d.event = 'buyer.open' and d.day >= ${from.toISOString().slice(0, 10)}::date and ${own} and ${staff} and ${tst} group by 1`);
  const c = new Map(created.map((x) => [x.day, x.n])), v = new Map(visits.map((x) => [x.day, x.n]));
  const fmt = new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" });
  const out: DayFact[] = [];
  for (let i = 13; i >= 0; i--) { const d = fmt.format(new Date(now.getTime() - i * 86_400_000)); out.push({ day: d, created: c.get(d) ?? 0, visits: v.get(d) ?? 0 }); }
  return out;
}

export type StaffName = { id: number; label: string };
/** Подписи сотрудников: только начало почты или конец телефона — полный адрес в отчёт не идёт. */
export async function staffLabels(partnerId: string): Promise<StaffName[]> {
  const r = await rows<{ id: string; email: string | null; phone: string | null }>(sql`select id, email, phone from partner_staff where partner_id = ${partnerId} order by id`);
  return r.map((x) => ({ id: Number(x.id), label: x.email ? x.email.split("@")[0]!.slice(0, 24) : x.phone ? `…${x.phone.slice(-4)}` : `№${x.id}` }));
}

// ——— сборка отчёта из фактов (чистые функции, без базы) ———

export const median = (a: number[]): number | null => {
  if (!a.length) return null;
  const s = [...a].sort((x, y) => x - y), m = s.length >> 1;
  return s.length % 2 ? s[m]! : Math.round(((s[m - 1]! + s[m]!) / 2) * 10) / 10;
};
const share = (n: number, d: number) => (d ? Math.round((n / d) * 1000) / 10 : null);

export type AgentRow = { staffId: number | null; label: string; created: number; done: number; failed: number; refunded: number; published: number };
export type Efficiency = { published: number | null; visited: number | null; shop: number | null };
export type Summary = {
  created: number; done: number; failed: number; published: number; refunded: number; withVisit: number; withShop: number;
  visits: number; repeatVisits: number; rooms: number; medianActiveSec: number | null; efficiency: Efficiency; fewData: boolean;
};

export function summarize(jobs: JobFact[], visits: VisitFact[]): Summary {
  const done = jobs.filter((j) => j.status === "done").length, failed = jobs.filter((j) => j.status === "failed" || j.status === "cancelled").length;
  const published = jobs.filter((j) => j.published).length, withVisit = jobs.filter((j) => j.visits > 0).length, withShop = jobs.filter((j) => j.shop > 0).length;
  const secs = visits.map((v) => v.activeSec).filter((x): x is number => x !== null);
  return {
    created: jobs.length, done, failed, published, refunded: jobs.filter((j) => j.refunded).length, withVisit, withShop,
    visits: visits.length, repeatVisits: visits.filter((v) => v.n > 1).length, rooms: jobs.reduce((a, j) => a + j.rooms, 0), medianActiveSec: median(secs),
    efficiency: { published: share(published, done), visited: share(withVisit, published), shop: share(withShop, published) },
    fewData: jobs.length < MIN_DATA || visits.length < MIN_DATA,
  };
}

export function byAgent(jobs: JobFact[], names: StaffName[]): AgentRow[] {
  const label = new Map(names.map((n) => [n.id, n.label]));
  const m = new Map<number | null, AgentRow>();
  for (const j of jobs) {
    const row = m.get(j.staffId) ?? { staffId: j.staffId, label: j.staffId === null ? "без автора (старые задания)" : label.get(j.staffId) ?? `№${j.staffId}`, created: 0, done: 0, failed: 0, refunded: 0, published: 0 };
    row.created += 1; row.done += j.status === "done" ? 1 : 0; row.failed += j.status === "failed" || j.status === "cancelled" ? 1 : 0;
    row.refunded += j.refunded ? 1 : 0; row.published += j.published ? 1 : 0;
    m.set(j.staffId, row);
  }
  return [...m.values()].sort((a, b) => b.created - a.created);
}
