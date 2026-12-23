// Задание партнёра API (`trial_jobs.partner_id`) публичными ручками /try не открывается (план partner-api-01 v4 § «Защита»: наружу партнёру —
// только закрытый список полей `/api/partner/v1/*`; стадии, кадры, текст и отчёт /try ему не отдаются). Ручки владельца и воркера — без этой проверки.

import { sql } from "drizzle-orm";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { validId } from "@/lib/trial/http";
import { rows } from "@/lib/trial/sql";

/** Номер правильного вида и не задание партнёра. Нет такой строки — true: «нет такого» ручка отвечает своим путём.
 *  API выключен (`lib/partner-api/switch.ts`) — только вид номера, без запроса к базе: как `validId` на origin/main. */
export async function openTrialId(id: string): Promise<boolean> {
  if (!validId(id)) return false;
  if (!partnerApiOn()) return true;
  const [r] = await rows<{ partner: boolean }>(sql`select partner_id is not null as partner from trial_jobs where id = ${id}`);
  return !r?.partner;
}
