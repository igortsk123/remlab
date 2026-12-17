// Пульс страницы агента (Z30 Ф6, план fon-try-07, ❓ 4): «страница открыта» для фото сразу. Ключ правки (`?k=`) — как у `rebuild-status`: чужой — 403, нет задания — 404,
// срок вышел — 410. Запись не чаще раза в `PULSE_WRITE_MIN_S` секунд (страница шлёт чаще — база не нагружается): знак нужен постановке фото, не журналу.

import { sql } from "drizzle-orm";
import { editKeyMatches } from "@/lib/trial/edit-key";
import { rows } from "@/lib/trial/sql";

export const PULSE_WRITE_MIN_S = 15;

export type Pulse = { ok: true } | { ok: false; status: 403 | 404 | 410; error: "forbidden" | "not_found" | "expired" };

export async function stampPulse(id: string, k: string): Promise<Pulse> {
  const [job] = await rows<{ status: string; edit_key_hash: string | null; past_term: boolean }>(sql`select status, edit_key_hash,
      coalesce(result_expires_at < now(), false) as past_term from trial_jobs where id = ${id}`);
  if (!job) return { ok: false, status: 404, error: "not_found" };
  if (job.status === "expired" || job.past_term) return { ok: false, status: 410, error: "expired" };
  if (!editKeyMatches(k, job.edit_key_hash)) return { ok: false, status: 403, error: "forbidden" };
  await rows(sql`update trial_jobs set page_seen_at = now() where id = ${id}
      and (page_seen_at is null or page_seen_at < now() - make_interval(secs => ${PULSE_WRITE_MIN_S})) returning id`);
  return { ok: true };
}
