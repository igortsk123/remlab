// Z177 · зона Г (K02): остаток пакета компании для экрана /try — сумма журнала `partner_limit_ledger` (резерв уже вычтен). Без записи и без блокировок:
// сгоревший по сроку пакет экран увидит при первой загрузке (402 с тем же текстом). Нет таблицы (миграция 095 не применена) или сбой — null: экран прежний.
import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";

export async function companyRemaining(partnerId: string): Promise<number | null> {
  try {
    const [r] = await rows<{ remaining: number }>(sql`select coalesce(sum(qty), 0)::int as remaining from partner_limit_ledger where partner_id = ${partnerId}`);
    return r ? r.remaining : null;
  } catch {
    return null;
  }
}
