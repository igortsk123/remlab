// Z195-Э4 (план vyzyvalshchik-01 п. 9, задание c2 15:50): расходы на чтение планов за сутки по общему учёту вызовов (`read_calls`) — для строки в «Статистике» бота Azure.
// Один источник: деньги — как их сообщил воркер при закрытии вызова (`usd`), `void` (запроса не было) не считается. Ключей тут нет. Отдаёт `GET /api/internal/read-spend` (токен сервера).
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { CALL_LOST_AFTER_MS } from "@/lib/trial/read-calls";
import { getPaidRead } from "@/lib/trial/read-switch";

export type Source = { calls: number; usd: number };
export type ReadSpend = {
  at: number; hours: number; calls: number; usd: number; failed: number; lost: number;
  bySource: { api: Source; subscription: Source }; errors: Record<string, number>; paidOff: boolean; paidOffReason: string;
};
type PathRow = { path: "api" | "subscription"; calls: number; usd: number; failed: number; lost: number };

export async function readSpend(hours = 24): Promise<ReadSpend> {
  const lostS = Math.round(CALL_LOST_AFTER_MS / 1000);
  const win = sql`opened_at > now() - make_interval(hours => ${hours}::int)`;
  const byPath = (await db().execute(sql`select path, count(*) filter (where state <> 'void')::int as calls,
      coalesce(sum(usd) filter (where state <> 'void'), 0)::float8 as usd, count(*) filter (where state = 'failed')::int as failed,
      count(*) filter (where state = 'lost' or (state in ('chosen', 'sent', 'answered') and opened_at < now() - make_interval(secs => ${lostS}::int)))::int as lost
    from read_calls where ${win} group by path`)) as unknown as PathRow[];
  const codes = (await db().execute(sql`select error_code, count(*)::int as n from read_calls where ${win} and error_code is not null group by error_code`)) as unknown as { error_code: string; n: number }[];
  const sw = await getPaidRead();
  const src = (p: "api" | "subscription"): Source => {
    const r = byPath.find((x) => x.path === p);
    return { calls: r?.calls ?? 0, usd: Number(r?.usd ?? 0) };
  };
  const sum = (k: "calls" | "failed" | "lost") => byPath.reduce((a, b) => a + (b[k] ?? 0), 0);
  return {
    at: Math.floor(Date.now() / 1000), hours, calls: sum("calls"), usd: byPath.reduce((a, b) => a + Number(b.usd ?? 0), 0), failed: sum("failed"), lost: sum("lost"),
    bySource: { api: src("api"), subscription: src("subscription") }, errors: Object.fromEntries(codes.map((c) => [c.error_code, c.n])), paidOff: sw.off, paidOffReason: sw.reason,
  };
}
