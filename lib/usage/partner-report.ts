// Отчёт использования для кабинета компании (Z177, зона З; kontrakt-z.md § 6, решения директора: агент видит только свои задания и «доступно / исчерпано»,
// бухгалтер — итоги и по агентам без списка заданий, администратор — всё по своей компании). Компания и роль — только из сессии, параметра `partner` нет.

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { byAgent, dayFacts, jobFacts, moneyFacts, productFacts, staffLabels, summarize, visitFacts, type AgentRow, type DayFact, type MoneyFact, type ProductFact, type Summary } from "@/lib/usage/queries";
import { scopeOf, windowOf, type UsageActor } from "@/lib/usage/scope";

export const CAPTION = "Считаем ссылки и визиты, а не людей. Переход в магазин — не покупка: что купили, нам неизвестно.";
export const CHANNEL_NAME: Record<string, string> = { lk: "Кабинет", try: "Сайт", api: "API" };

export type JobLine = {
  id: string; createdAt: string; agent: string; channel: string; status: string; expiresAt: string | null; published: boolean; visits: number; shop: number; link: string | null;
};
export type PartnerUsage = {
  ok: true; role: UsageActor["role"]; window: { from: string; to: string }; caption: string; summary: Summary;
  money: MoneyFact & { remaining: number | null; available: boolean };
  days: DayFact[]; agents: AgentRow[]; agentOptions: { id: number; label: string }[]; agentFilter: number | null; jobs: JobLine[] | null; jobsMore: number; products: ProductFact[];
};
export type Params = { from?: string | null; to?: string | null; agent?: string | null };

const MAX_JOBS = 50;
const dayStr = (d: Date) => d.toISOString().slice(0, 10);

export async function buildPartnerUsage(actor: UsageActor, p: Params, now = new Date(), tz = process.env.USAGE_TZ || "Europe/London"): Promise<PartnerUsage> {
  const win = windowOf(p.from, p.to, now);
  const names = await staffLabels(actor.partnerId);
  const asked = p.agent && /^\d{1,9}$/.test(p.agent) ? Number(p.agent) : null;
  // чужого сотрудника не принимаем: фильтр только по тем, кто есть в этой компании
  const agentFilter = actor.role === "agent" ? actor.staffId : asked !== null && names.some((n) => n.id === asked) ? asked : null;
  const scope = scopeOf(actor, agentFilter);
  const [jobs, visits, money, days, products] = await Promise.all([jobFacts(scope, win), visitFacts(scope, win), moneyFacts(scope, win), dayFacts(scope, now, tz), productFacts(scope, win)]);
  const [led] = await rows<{ remaining: number }>(sql`select coalesce(sum(qty), 0)::int as remaining from partner_limit_ledger where partner_id = ${actor.partnerId}`);
  const remaining = led?.remaining ?? 0;
  const agents = byAgent(jobs, names);
  const label = new Map(names.map((n) => [n.id, n.label]));
  const lines: JobLine[] | null = actor.role === "accountant" ? null : jobs.slice(0, MAX_JOBS).map((j) => ({
    id: j.id, createdAt: j.createdAt, agent: j.staffId === null ? "без автора" : label.get(j.staffId) ?? `№${j.staffId}`, channel: CHANNEL_NAME[j.channel ?? ""] ?? "—", status: j.status,
    expiresAt: j.expiresAt, published: j.published, visits: j.visits, shop: j.shop, link: j.published ? `/try/${j.id}/tour` : null,
  }));
  return {
    ok: true, role: actor.role, window: { from: dayStr(win.from), to: dayStr(new Date(win.to.getTime() - 1)) }, caption: CAPTION, summary: summarize(jobs, visits),
    money: { ...money, remaining: actor.role === "agent" ? null : remaining, available: remaining > 0 },
    days, agents, agentOptions: actor.role === "agent" ? [] : names, agentFilter, jobs: lines, jobsMore: lines ? Math.max(0, jobs.length - lines.length) : 0, products,
  };
}

const cell = (v: string | number | boolean | null) => {
  let s = v === null ? "" : typeof v === "boolean" ? (v ? "да" : "нет") : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;   // не даём таблице принять текст за формулу
  return /[;"\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
};
const csv = (head: string[], body: (string | number | boolean | null)[][]) => "﻿" + [head, ...body].map((r) => r.map(cell).join(";")).join("\r\n") + "\r\n";

/** Выгрузка: задания (администратор, агент) или итоги по агентам (бухгалтер — списка заданий у него нет). */
export function usageCsv(r: PartnerUsage): string {
  if (r.jobs) {
    return csv(["Создано", "Номер", "Автор", "Канал", "Статус", "Ссылка действует до", "Опубликовано", "Визитов", "Переходов в магазин"],
      r.jobs.map((j) => [j.createdAt, j.id, j.agent, j.channel, j.status, j.expiresAt, j.published, j.visits, j.shop]));
  }
  return csv(["Автор", "Создано", "Готово", "Ошибки", "Возвраты", "Опубликовано"], r.agents.map((a) => [a.label, a.created, a.done, a.failed, a.refunded, a.published]));
}
