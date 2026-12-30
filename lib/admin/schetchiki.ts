// Итоги партнёра для шапки его страницы в «Админ» (Z177-n95, страница n56; находка a1 6/7): пять чисел из существующих таблиц, без новых.
// `GET /api/admin/partners/<id>/schetchiki`. Только чтение: ничего не списывает и не сжигает (в отличие от `lkLimit`).

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { daysTo, nextExpiry } from "@/lib/partner-api/srok";

export type Schetchiki = {
  /** Открытые счета: выставлены, не оплачены и не заменены новым (то же, что «Ждут оплаты» в «Админ → Счета»). */
  scheta_k_oplate: number;
  /** Сотрудники партнёра, которым открыт вход в кабинет (`partner_staff.active`). */
  dostup_sotrudnikov: number;
  /** Действующие ключи API (`partner_keys.active`). */
  kluchej: number;
  /** Загрузки планировок за последние 30 суток (`trial_jobs` партнёра). */
  zagruzok_30d: number;
  /** Ближайшее сгорание остатка: когда (ISO, UTC), сколько планировок сгорит, через сколько дней; null — гореть нечему. */
  /** То же, одной датой (ISO, UTC) — для строки «Остаток до …»; null — гореть нечему. */
  srok_ostatka_do: string | null;
  srok_ostatka: { istekaet: string; ostatok: number; dnej: number } | null;
};

/** null — такого партнёра нет. */
export async function schetchikiOf(partnerId: string, now = new Date()): Promise<Schetchiki | null> {
  const [r] = await rows<{ scheta: number; staff: number; keys: number; jobs: number }>(sql`
    select
      (select count(*) from partner_topup_requests t where t.partner_id = p.id and t.invoice_no is not null and t.topup_ledger_id is null and t.status = 'open')::int as scheta,
      (select count(*) from partner_staff s where s.partner_id = p.id and s.active)::int as staff,
      (select count(*) from partner_keys k where k.partner_id = p.id and k.active)::int as keys,
      (select count(*) from trial_jobs j where j.partner_id = p.id and j.created_at > now() - interval '30 days')::int as jobs
    from partners p where p.id = ${partnerId}`);
  if (!r) return null;
  const e = await nextExpiry(partnerId);
  return {
    scheta_k_oplate: r.scheta,
    dostup_sotrudnikov: r.staff,
    kluchej: r.keys,
    zagruzok_30d: r.jobs,
    srok_ostatka_do: e ? e.at : null,
    srok_ostatka: e ? { istekaet: e.at, ostatok: e.qty, dnej: daysTo(e.at, now) } : null,
  };
}
