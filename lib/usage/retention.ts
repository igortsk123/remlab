// Срок хранения событий использования (Z177, зона З; решение владельца: сырые события 365 дней, дневная сводка 730).
// Z149-s3 (Astra, решение директора 12:40): действия покупателя в туре — открытие товара, замена «было → стало», переход в магазин — 90 дней.
// Функцию зовёт суточная уборка (`modules/retention/run.ts`) в своей транзакции — строку-вызов вставляет владелец этого файла (директор).

import { usageStore, type Exec } from "@/lib/usage/store";

type Env = Record<string, string | undefined>;
export const USAGE_EVENTS_DAYS = 365;
export const USAGE_DAILY_DAYS = 730;
export const USAGE_ACTIONS_DAYS = 90;
/** События-действия покупателя над товаром: у них срок короче общего. Без IP и без личного — только номер задания, визита и товара. */
export const USAGE_ACTIONS = ["product.open", "product.replace", "shop.click"] as const;

const days = (v: string | undefined, dflt: number) => { const n = Number(v); return Number.isInteger(n) && n >= 1 ? n : dflt; };
export const usageEventsDays = (env: Env = process.env) => days(env.USAGE_EVENTS_DAYS, USAGE_EVENTS_DAYS);
export const usageDailyDays = (env: Env = process.env) => days(env.USAGE_DAILY_DAYS, USAGE_DAILY_DAYS);
export const usageActionsDays = (env: Env = process.env) => days(env.USAGE_ACTIONS_DAYS, USAGE_ACTIONS_DAYS);

export type UsageRetention = { kind: string; days: number; deleted: number };

/** Удаляет события старше срока и сводку старше своего срока; возвращает строки отчёта уборки (формат `TrialRetention`). */
export async function purgeUsage(tx: Exec | undefined, now: Date, env: Env = process.env): Promise<UsageRetention[]> {
  const ed = usageEventsDays(env), dd = usageDailyDays(env), ad = Math.min(usageActionsDays(env), ed);
  const eventsBefore = new Date(now.getTime() - ed * 86_400_000);
  const dailyBefore = new Date(now.getTime() - dd * 86_400_000).toISOString().slice(0, 10);
  const r = await usageStore().purge(eventsBefore, dailyBefore, tx, { before: new Date(now.getTime() - ad * 86_400_000), names: USAGE_ACTIONS });
  return [{ kind: "usage_events", days: ed, deleted: r.events }, { kind: "usage_daily", days: dd, deleted: r.daily }, { kind: "usage_actions", days: ad, deleted: r.actions }];
}
