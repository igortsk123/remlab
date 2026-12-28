// Срок хранения событий использования (Z177, зона З; решение владельца: сырые события 365 дней, дневная сводка 730).
// Функцию зовёт суточная уборка (`modules/retention/run.ts`) в своей транзакции — строку-вызов вставляет владелец этого файла (директор).

import { usageStore, type Exec } from "@/lib/usage/store";

type Env = Record<string, string | undefined>;
export const USAGE_EVENTS_DAYS = 365;
export const USAGE_DAILY_DAYS = 730;

const days = (v: string | undefined, dflt: number) => { const n = Number(v); return Number.isInteger(n) && n >= 1 ? n : dflt; };
export const usageEventsDays = (env: Env = process.env) => days(env.USAGE_EVENTS_DAYS, USAGE_EVENTS_DAYS);
export const usageDailyDays = (env: Env = process.env) => days(env.USAGE_DAILY_DAYS, USAGE_DAILY_DAYS);

export type UsageRetention = { kind: string; days: number; deleted: number };

/** Удаляет события старше срока и сводку старше своего срока; возвращает строки отчёта уборки (формат `TrialRetention`). */
export async function purgeUsage(tx: Exec | undefined, now: Date, env: Env = process.env): Promise<UsageRetention[]> {
  const ed = usageEventsDays(env), dd = usageDailyDays(env);
  const eventsBefore = new Date(now.getTime() - ed * 86_400_000);
  const dailyBefore = new Date(now.getTime() - dd * 86_400_000).toISOString().slice(0, 10);
  const r = await usageStore().purge(eventsBefore, dailyBefore, tx);
  return [{ kind: "usage_events", days: ed, deleted: r.events }, { kind: "usage_daily", days: dd, deleted: r.daily }];
}
