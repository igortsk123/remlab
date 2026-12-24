// Откуда «Все загрузки» берут IP и браузер загрузки и подтверждения: таблица `trial_access_log` (T-20261223-admin-klyuchi, рабочий 1; договор —
// `remlab-logs/T-20261223-admin-klyuchi/kontrakt-chteniya.md`). Правило то же, что у его ручки чтения: берётся ПЕРВАЯ загрузка и ПЕРВОЕ подтверждение
// задания; нет записи (запись IP выключена или событие было раньше) — нет ключа в Map, экран показывает прочерк.
// Ручку по HTTP с ключом админа не зовём: экран в том же приложении и входит по своей cookie владельца, данные читаем тем же запросом.

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { IP_Q_RE, adminFlags } from "@/lib/trial/admin";

export type Access = {
  uploadIp: string | null;
  uploadUa: string | null;
  confirmIp: string | null;
  confirmUa: string | null;
  confirmAt: string | null;
};

/** Запись IP посетителей сейчас включена (`TRIAL_ACCESS_LOG=1`). Читаем журнал всегда: записи могли быть до выключения. */
export const accessLogOn = (): boolean => adminFlags().accessLog;

type Raw = { job_id: string; up_ip: string | null; up_ua: string | null; cf_ip: string | null; cf_ua: string | null; cf_at: string | null };

/** Адрес и браузер по номерам заданий; нет записи — нет ключа в Map. */
export async function accessFor(ids: string[]): Promise<Map<string, Access>> {
  const out = new Map<string, Access>();
  if (!ids.length) return out;
  const r = await rows<Raw>(sql`select job_id,
      (array_agg(ip order by at, id) filter (where event = 'upload'))[1] as up_ip,
      (array_agg(user_agent order by at, id) filter (where event = 'upload'))[1] as up_ua,
      (array_agg(ip order by at, id) filter (where event = 'confirm'))[1] as cf_ip,
      (array_agg(user_agent order by at, id) filter (where event = 'confirm'))[1] as cf_ua,
      to_char(min(at) filter (where event = 'confirm') at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as cf_at
    from trial_access_log where event in ('upload', 'confirm') and job_id in (${sql.join(ids.map((i) => sql`${i}`), sql`, `)}) group by job_id`);
  for (const x of r) out.set(x.job_id, { uploadIp: x.up_ip, uploadUa: x.up_ua, confirmIp: x.cf_ip, confirmUa: x.cf_ua, confirmAt: x.cf_at });
  return out;
}

/** Номера заданий, у которых IP загрузки или подтверждения равен `ip` или начинается с него (`203.0.113.` найдёт `203.0.113.7`). Не похоже на IP — пусто. */
export async function jobsByIp(ip: string): Promise<string[]> {
  if (!IP_Q_RE.test(ip)) return [];
  const r = await rows<{ job_id: string }>(sql`select distinct job_id from trial_access_log
    where event in ('upload', 'confirm') and ip like ${ip + "%"} limit 1000`);
  return r.map((x) => x.job_id);
}
