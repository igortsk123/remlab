// Задание партнёра API (`trial_jobs.partner_id`) публичными ручками /try не открывается (план partner-api-01 v4 § «Защита»: наружу партнёру —
// только закрытый список полей `/api/partner/v1/*`; стадии, кадры, текст и отчёт /try ему не отдаются). Ручки владельца и воркера — без этой проверки.

import { sql } from "drizzle-orm";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { tryLoginOn } from "@/lib/trial/agent-switch";
import { validId } from "@/lib/trial/http";
import { rows } from "@/lib/trial/sql";

/** Z177 (зона Г): «редактируемое» задание партнёра — созданное в кабинете (`lk`) или в авторизованном /try (`try`). Агент правит его по ключу `k` как обычное
 *  задание /try; канал `api` (и старые задания без канала) закрыт и открывается только как тур покупателя. ОДНО условие на всех (зоны Б, В, З не копируют его). */
export const EDITABLE_CHANNELS: readonly string[] = ["lk", "try"];
export const isEditableJob = (j: { partner_id?: string | null; source_channel?: string | null; legacy?: boolean | null }): boolean =>
  Boolean(j.partner_id) && !j.legacy && EDITABLE_CHANNELS.includes(j.source_channel ?? "");   // legacy = старое задание до миграции 095: ключа нет, правка — только из кабинета

/** Номер правильного вида и не задание партнёра. Нет такой строки — true: «нет такого» ручка отвечает своим путём.
 *  API выключен (`lib/partner-api/switch.ts`) — только вид номера, без запроса к базе: как `validId` на origin/main.
 *  `TRY_LOGIN=1` (Z177): задание партнёра канала `lk`/`try` тоже открыто — каждая ручка всё равно требует верный ключ правки `k`. */
export async function openTrialId(id: string): Promise<boolean> {
  if (!validId(id)) return false;
  if (tryLoginOn()) {
    const [e] = await rows<{ partner: boolean; source_channel: string | null; legacy: boolean }>(sql`select partner_id is not null as partner, source_channel,
        coalesce(legacy, false) as legacy from trial_jobs where id = ${id}`);
    return !e?.partner || isEditableJob({ partner_id: "x", source_channel: e.source_channel, legacy: e.legacy });
  }
  if (!partnerApiOn()) return true;
  const [r] = await rows<{ partner: boolean }>(sql`select partner_id is not null as partner from trial_jobs where id = ${id}`);
  return !r?.partner;
}

/** Тур готового задания партнёра виден по ссылке `…/try/<номер>/tour?quiz=1` (договор п. 1.2 и 3.2: результат — чертёж и ссылка на 3D): только пока задание
 *  готово, не снято партнёром и срок результата не вышел. Остановка партнёра туры не закрывает — они остаются до конца срока (директор 25.12).
 *  Одно условие и для страницы тура, и для ссылки в API (`tourUrlOf`). Алиас таблицы — `j`. */
export const TOUR_LIVE_SQL = sql`(j.status = 'done' and j.partner_revoked_at is null and j.result_expires_at > now())`;

/** Как `openTrialId`, но ТОЛЬКО для страницы тура (`app/try/[id]/tour`): живое задание партнёра открыто покупателю, остальные ручки /try партнёра по-прежнему закрыты. */
export async function openTourId(id: string): Promise<boolean> {
  if (!validId(id)) return false;
  if (!partnerApiOn()) return true;
  const [r] = await rows<{ partner: boolean; live: boolean }>(sql`select j.partner_id is not null as partner, ${TOUR_LIVE_SQL} as live from trial_jobs j where j.id = ${id}`);
  return !r?.partner || r.live;
}
