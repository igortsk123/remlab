// Z195-Э4 (план vyzyvalshchik-01 п. 6): рубильник платного чтения НА СЕРВЕРЕ — одна строка `read_switch` (миграция 102). Выключен → `openCall(path = 'api')` отвечает `api_off`:
// платный вызов не уходит ни у воркера дома, ни у запасного исполнителя вне дома (оба сперва спрашивают сервер учёта). Подписка и уже идущий вызов не затронуты.
// Отдельно от файла `~/.config/remlab/trial-opus-put` на машине воркера (тот выбирает путь «подписка / API» у одного воркера и остаётся как был).
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";

export type PaidRead = { off: boolean; reason: string; by: string; at: string | null };
type Row = { paid_off: boolean; reason: string; changed_by: string; changed_at: string | Date | null };
const rowsOf = async (q: ReturnType<typeof sql>) => (await db().execute(q)) as unknown as Row[];
const shape = (r: Row | undefined): PaidRead => ({ off: r?.paid_off === true, reason: r?.reason ?? "", by: r?.changed_by ?? "", at: r?.changed_at ? new Date(r.changed_at).toISOString() : null });

/** Платное чтение выключено? Нет строки (миграция не применена) — считаем включённым, как до Э4. */
export async function getPaidRead(): Promise<PaidRead> {
  return shape((await rowsOf(sql`select paid_off, reason, changed_by, changed_at from read_switch where id = 1`))[0]);
}

/** Выключить (`off = true`) или включить платное чтение. `reason` и `by` — для строки и для экрана «Статистика»; без секретов. */
export async function setPaidRead(off: boolean, reason: string, by: string): Promise<PaidRead> {
  const rows = await rowsOf(sql`insert into read_switch (id, paid_off, reason, changed_by, changed_at) values (1, ${off}, ${reason.slice(0, 300)}, ${by.slice(0, 80)}, now())
    on conflict (id) do update set paid_off = excluded.paid_off, reason = excluded.reason, changed_by = excluded.changed_by, changed_at = now()
    returning paid_off, reason, changed_by, changed_at`);
  return shape(rows[0]);
}
