// Хранилище событий использования (Z177, зона З): Postgres (`DATABASE_URL`) или память процесса (тесты). Деньги, стадии и подтверждение здесь НЕ хранятся.
// Данные задания (компания, автор, канал, «тест», открыт ли тур покупателю) читаются из `trial_jobs` через `to_jsonb(j)`: колонки зоны А
// (`created_by_staff_id`, `source_channel`) и `is_test` (ветка a3, 094) могут быть ещё не применены — тогда значение просто пусто, запрос не падает.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { CONFIRMED_SQL } from "@/lib/trial/buyer-gate";
import { TOUR_LIVE_SQL } from "@/lib/trial/open-id";
import type { Channel, Device } from "@/lib/usage/events";

export type Exec = { execute: (q: SQL) => Promise<unknown> };

export type UsageRow = {
  at: Date; event: string; partnerId: string | null; staffId: number | null; channel: Channel | null; jobId: string | null; sid: string | null;
  roomKey: string | null; itemId: string | null; device: Device | null; meta: Record<string, unknown>; dedup: string | null; isTest: boolean;
};
export type PutOpts = { upsert: boolean; daily: boolean; day: string };
export type Put = "inserted" | "updated" | "dup";
export type JobInfo = {
  partnerId: string | null; isTest: boolean; staffId: number | null; channel: Channel | null; status: string; editKeyHash: string | null;
  /** Тур открыт покупателю: готов, не снят, срок не вышел и (для задания без компании с ключом агента) подтверждён. */
  open: boolean;
};
export type Visit = { rows: number; firstAt: Date | null };

export interface UsageStore {
  put(row: UsageRow, o: PutOpts, tx?: Exec): Promise<Put>;
  job(id: string): Promise<JobInfo | null>;
  visit(jobId: string, sid: string): Promise<Visit>;
  /** `actions` — события-действия покупателя со своим (коротким) сроком: удаляются раньше общего (Z149-s3). */
  purge(eventsBefore: Date, dailyBefore: string, tx?: Exec, actions?: { before: Date; names: readonly string[] }): Promise<{ events: number; daily: number; actions: number }>;
}

export type DailyRow = { day: string; partnerId: string; staffId: number; channel: string; event: string; isTest: boolean; n: number };
const dailyKey = (r: Omit<DailyRow, "n">) => [r.day, r.partnerId, r.staffId, r.channel, r.event, r.isTest ? 1 : 0].join("|");

export class MemoryUsageStore implements UsageStore {
  readonly rows: (UsageRow & { id: number })[] = [];
  readonly daily = new Map<string, DailyRow>();
  readonly jobs = new Map<string, JobInfo>();
  private seq = 0;

  async put(row: UsageRow, o: PutOpts): Promise<Put> {
    const same = row.dedup ? this.rows.find((r) => r.dedup === row.dedup) : undefined;
    if (same) {
      const had = Number(same.meta.activeSec ?? 0);
      if (o.upsert && had < Number(row.meta.activeSec ?? 0)) { same.at = row.at; same.meta = row.meta; return "updated"; }
      return "dup";
    }
    this.rows.push({ ...row, meta: { ...row.meta }, id: ++this.seq });
    if (o.daily) {
      const k = { day: o.day, partnerId: row.partnerId ?? "", staffId: row.staffId ?? 0, channel: row.channel ?? "", event: row.event, isTest: row.isTest };
      const cur = this.daily.get(dailyKey(k));
      if (cur) cur.n += 1; else this.daily.set(dailyKey(k), { ...k, n: 1 });
    }
    return "inserted";
  }
  async job(id: string) { return this.jobs.get(id) ?? null; }
  async visit(jobId: string, sid: string): Promise<Visit> {
    const mine = this.rows.filter((r) => r.jobId === jobId && r.sid === sid);
    const open = mine.filter((r) => r.event === "buyer.open").map((r) => r.at.getTime());
    return { rows: mine.length, firstAt: open.length ? new Date(Math.min(...open)) : null };
  }
  async purge(eventsBefore: Date, dailyBefore: string, _tx?: Exec, actions?: { before: Date; names: readonly string[] }) {
    const old = actions ? this.rows.filter((r) => actions.names.includes(r.event) && r.at < actions.before) : [];
    if (old.length) this.rows.splice(0, this.rows.length, ...this.rows.filter((r) => !old.includes(r)));
    const keep = this.rows.filter((r) => r.at >= eventsBefore);
    const events = this.rows.length - keep.length;
    this.rows.splice(0, this.rows.length, ...keep);
    let daily = 0;
    for (const [k, v] of [...this.daily]) if (v.day < dailyBefore) { this.daily.delete(k); daily += 1; }
    return { events, daily, actions: old.length };
  }
}

type JobRow = { partner_id: string | null; status: string; edit_key_hash: string | null; is_test: boolean; staff_id: number | null; channel: string | null; open: boolean };

export class PgUsageStore implements UsageStore {
  async put(row: UsageRow, o: PutOpts, tx?: Exec): Promise<Put> {
    if (!tx) return db().transaction((t) => this.put(row, o, t as unknown as Exec));
    const at = row.at.toISOString();
    const vals = sql`(${at}::timestamptz, ${row.event}, ${row.partnerId}, ${row.staffId}, ${row.channel}, ${row.jobId}, ${row.sid}, ${row.roomKey}, ${row.itemId}, ${row.device},
      ${JSON.stringify(row.meta)}::jsonb, ${row.dedup}, ${row.isTest})`;
    const cols = sql`insert into usage_events (at, event, partner_id, staff_id, channel, job_id, sid, room_key, item_id, device, meta, dedup, is_test) values`;
    let result: Put;
    if (o.upsert && row.dedup) {
      const r = (await tx.execute(sql`${cols} ${vals} on conflict (dedup) where dedup is not null do update set at = excluded.at, meta = excluded.meta
        where coalesce((usage_events.meta->>'activeSec')::int, 0) < coalesce((excluded.meta->>'activeSec')::int, 0)
        returning (xmax = 0) as inserted`)) as unknown as { inserted: boolean }[];
      result = r.length === 0 ? "dup" : r[0]!.inserted ? "inserted" : "updated";
    } else {
      const r = (await tx.execute(sql`${cols} ${vals} on conflict (dedup) where dedup is not null do nothing returning id`)) as unknown as unknown[];
      result = r.length ? "inserted" : "dup";
    }
    if (result === "inserted" && o.daily) {
      await tx.execute(sql`insert into usage_daily (day, partner_id, staff_id, channel, event, is_test, n)
        values (${o.day}::date, ${row.partnerId ?? ""}, ${row.staffId ?? 0}, ${row.channel ?? ""}, ${row.event}, ${row.isTest}, 1)
        on conflict (day, partner_id, staff_id, channel, event, is_test) do update set n = usage_daily.n + 1`);
    }
    return result;
  }

  async job(id: string): Promise<JobInfo | null> {
    const r = (await db().execute(sql`select j.partner_id, j.status, j.edit_key_hash,
        coalesce((to_jsonb(j)->>'is_test')::boolean, false) as is_test,
        (to_jsonb(j)->>'created_by_staff_id')::int as staff_id,
        to_jsonb(j)->>'source_channel' as channel,
        (${TOUR_LIVE_SQL} and (j.partner_id is not null or j.edit_key_hash is null or ${CONFIRMED_SQL})) as open
      from trial_jobs j where j.id = ${id}`)) as unknown as JobRow[];
    const j = r[0];
    if (!j) return null;
    const ch = j.channel === "lk" || j.channel === "try" || j.channel === "api" ? j.channel : null;
    return { partnerId: j.partner_id, isTest: j.is_test, staffId: j.staff_id, channel: ch, status: j.status, editKeyHash: j.edit_key_hash, open: j.open };
  }

  async visit(jobId: string, sid: string): Promise<Visit> {
    const r = (await db().execute(sql`select count(*)::int as n, min(at) filter (where event = 'buyer.open') as first_at
      from usage_events where job_id = ${jobId} and sid = ${sid}`)) as unknown as { n: number; first_at: Date | string | null }[];
    return { rows: r[0]?.n ?? 0, firstAt: r[0]?.first_at ? new Date(r[0].first_at) : null };
  }

  async purge(eventsBefore: Date, dailyBefore: string, tx?: Exec, actions?: { before: Date; names: readonly string[] }) {
    const ex = tx ?? db();
    const a = actions && actions.names.length
      ? ((await ex.execute(sql`with d as (delete from usage_events where event in (${sql.join(actions.names.map((n) => sql`${n}`), sql`, `)}) and at < ${actions.before.toISOString()}::timestamptz returning 1) select count(*)::int as n from d`)) as unknown as { n: number }[])
      : [];
    const e = (await ex.execute(sql`with d as (delete from usage_events where at < ${eventsBefore.toISOString()}::timestamptz returning 1) select count(*)::int as n from d`)) as unknown as { n: number }[];
    const d = (await ex.execute(sql`with d as (delete from usage_daily where day < ${dailyBefore}::date returning 1) select count(*)::int as n from d`)) as unknown as { n: number }[];
    return { events: e[0]?.n ?? 0, daily: d[0]?.n ?? 0, actions: a[0]?.n ?? 0 };
  }
}

const g = globalThis as unknown as { __remlabUsage?: UsageStore };
export function usageStore(): UsageStore {
  g.__remlabUsage ??= process.env.DATABASE_URL ? new PgUsageStore() : new MemoryUsageStore();
  return g.__remlabUsage;
}
