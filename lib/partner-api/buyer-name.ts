// Короткое имя партнёра для страницы покупателя `/try/later?p=<id>` (d1: «Сайт «Домклик» временно не принимает…»). Только имя — ни лимита, ни статуса, ни почты.
// Чужой, пустой, кривой или повторённый id → null: страница показывает вид «без имени», не 404 (покупателю причина не нужна). Остановленного партнёра имя
// тоже отдаём: экран у него тот же.

import { sql } from "drizzle-orm";
import { buyerPartnerName } from "@/contracts/partner-api";
import { rows } from "@/lib/trial/sql";

const ID_RE = /^[a-z0-9][a-z0-9-]{1,39}$/;               // как check в таблице `partners`

export async function buyerNameOf(param: string | string[] | undefined): Promise<string | null> {
  const id = Array.isArray(param) ? param[0] : param;
  if (!id || !ID_RE.test(id)) return null;
  try {
    const r = await rows<{ name: string }>(sql`select name from partners where id = ${id}`);
    return buyerPartnerName(r[0]?.name);
  } catch {
    return null;                                            // базы нет или сбой — страница всё равно открывается
  }
}
