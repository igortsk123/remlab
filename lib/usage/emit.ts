// Запись события использования (Z177, зона З; контракт kontrakt-z.md § 3.3): ЕДИНСТВЕННАЯ функция, которую зовут остальные зоны.
// Никогда не бросает исключение — статистика не ломает работу; ошибки считает (`usageStats.failed`). Компания, автор, канал и признак «тест»
// при `jobId` берутся из задания, если вызывающий их не передал. В транзакцию вызывающего (`tx`) пишется, если она передана.

import { EVENTS, isEventName, MAX_ACTIVE_SEC, type UsageFields } from "@/lib/usage/events";
import { usageStore, type Exec, type UsageRow } from "@/lib/usage/store";

export const usageStats = { written: 0, failed: 0, lastError: "" };

/** Часовой пояс для дневной сводки: у компаний /try нет своего пояса, по умолчанию Лондон (`USAGE_TZ` — другой). */
const tzOf = (env = process.env) => env.USAGE_TZ || "Europe/London";
export const dayIn = (d: Date, tz: string): string => new Intl.DateTimeFormat("en-CA", { timeZone: tz, year: "numeric", month: "2-digit", day: "2-digit" }).format(d);

const minute = (d: Date) => Math.floor(d.getTime() / 60_000);

/** Ключ защиты от дублей по правилу имени события (контракт § 2.4). null — повторы допустимы. */
export function dedupOf(name: string, f: UsageFields, at: Date): string | null {
  if (f.dedup !== undefined) return f.dedup;
  const j = f.jobId ?? "", s = f.sid ?? "";
  switch (name) {
    case "buyer.open": case "buyer.view_3d": case "buyer.pulse": return s && j ? [name, j, s].join("|") : null;
    case "buyer.room_view": case "buyer.photo_view": return s && j ? [name, j, s, f.roomKey ?? ""].join("|") : null;
    case "product.open": return s && j ? [name, j, s, f.itemId ?? ""].join("|") : null;
    // Z149-s3 (Astra, решение директора 12:40): переход в магазин и замена — один раз за визит: магазин — на товар, замена — на пару «было → стало»
    case "shop.click": return s && j ? [name, j, s, f.itemId ?? ""].join("|") : null;
    case "product.replace": return s && j ? [name, j, s, f.itemId ?? "", String(f.detail?.from ?? "")].join("|") : null;
    case "tour.link_copied": case "agent.open_editor": return j ? [name, j, f.staffId ?? "", minute(at)].join("|") : null;
    default: return null;
  }
}

export async function usageEvent(name: string, f: UsageFields = {}, tx?: Exec): Promise<void> {
  try {
    if (name === "job.rejected") name = "intake.rejected";   // синоним: В и А называли отказ приёма по-разному
    if (!isEventName(name)) throw new Error(`unknown_event:${name.slice(0, 40)}`);
    const parsed = EVENTS[name].safeParse(f.why ? { ...(f.detail ?? {}), why: f.why } : f.detail ?? {});
    if (!parsed.success) throw new Error(`bad_detail:${name}`);
    const detail = parsed.data as Record<string, unknown>;
    if (name === "buyer.pulse") detail.activeSec = Math.min(Number(detail.activeSec) || 0, MAX_ACTIVE_SEC);
    const store = usageStore();
    const at = f.at ?? new Date();
    const needJob = !!f.jobId && (f.partnerId === undefined || f.staffId === undefined || f.channel === undefined || f.isTest === undefined);
    const job = needJob ? await store.job(f.jobId!) : null;
    const row: UsageRow = {
      at, event: name, jobId: f.jobId ?? null, sid: f.sid ?? null, roomKey: f.roomKey ?? null, itemId: f.itemId ?? null, device: f.device ?? null,
      partnerId: f.partnerId !== undefined ? f.partnerId : job?.partnerId ?? null,
      staffId: f.staffId !== undefined ? f.staffId : job?.staffId ?? null,
      channel: f.channel !== undefined ? f.channel : job?.channel ?? null,
      isTest: f.isTest ?? job?.isTest ?? false,
      meta: detail, dedup: dedupOf(name, f, at),
    };
    const put = await store.put(row, { upsert: name === "buyer.pulse", daily: name !== "buyer.pulse", day: dayIn(at, tzOf()) }, tx);
    if (put !== "dup") usageStats.written += 1;
  } catch (e) {
    usageStats.failed += 1;
    usageStats.lastError = e instanceof Error ? e.message.slice(0, 200) : "error";
  }
}
