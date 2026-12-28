// Письма «3D-тур скоро закончится» (Z134, владелец 28.12, TG 7309): за `turPismoZaDnej[0]` (14) суток и ещё раз за `[1]` (3) — числа в `lib/lk/usloviya.json`.
// Льготного срока после конца НЕТ: тур удаляется в срок. Одно письмо на партнёра и порог (все задания, чей срок попал в окно), а не по письму на планировку.
// Служебное предупреждение: выключатель «писать партнёру» (`low_mail`) его не гасит. Не ставим остановленному партнёру (он не продлевает), отозванным и не готовым заданиям.
// Окно порога — (следующий порог, порог]: задание, до конца которого уже меньше 3 суток, получает только письмо «за 3», не два сразу.
// Очередь — `partner_tour_notice` (091); повторы 1, 5, 15, 60 мин — как у писем о лимите; почта — `lib/leads/mailer.ts`.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { sendLeadEmail } from "@/lib/leads/mailer";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { MAIL_BACKOFF_MIN, type Mailer } from "@/lib/partner-api/limit-mail";
import { dateRu } from "@/lib/partner-api/srok";
import { plural } from "@/lib/lk/limit-view";
import { partnerTourDays } from "@/lib/trial/config";
import USLOVIYA from "@/lib/lk/usloviya.json";
import { rows } from "@/lib/trial/sql";

type Env = Record<string, string | undefined>;
export type TourFlush = { queued: number; sent: number; retried: number; failed: number; noEmail: number; off: number };
const LEASE_MS = 2 * 60_000;

/** Пороги по убыванию: [14, 3]; для каждого — нижняя граница окна (следующий порог, для последнего — 0). */
export function thresholds(list: readonly number[] = USLOVIYA.turPismoZaDnej): { days: number; lower: number }[] {
  const d = [...new Set(list)].filter((x) => Number.isInteger(x) && x > 0).sort((a, b) => b - a);
  return d.map((days, i) => ({ days, lower: d[i + 1] ?? 0 }));
}

/** Текст письма: когда закончится, у скольких планировок, что сделать. Без внутренних слов. */
export function tourMail(name: string, days: number, qty: number, firstUntil: string): { subject: string; text: string } {
  const sutki = plural(days, "сутки", "суток", "суток");
  const prodlit = partnerTourDays();
  return {
    subject: `remont-lab: 3D-тур закончится через ${days} ${sutki}`,
    text: `Здравствуйте!\n\nУ «${name}» через ${days} ${sutki} (ближайший — ${dateRu(firstUntil)}) заканчивается хранение 3D-тура у ${qty} ${plural(qty, "планировки", "планировок", "планировок")}. `
      + `После окончания срока тур удаляется, отсрочки нет.\nПродлить на ${prodlit} дней можно в личном кабинете: «Задания» → «Продлить тур»; за каждое продление списывается 1 планировка из пакета.\n\nremont-lab`,
  };
}

/** Поставить в очередь задания, чей срок попал в окно порога. Идемпотентно: повторный запуск ничего не добавит (unique по заданию, порогу и концу срока). */
export async function queueTourNotices(now = new Date()): Promise<number> {
  let n = 0;
  const at = now.toISOString();
  for (const t of thresholds()) {
    const got = await rows<{ id: string }>(sql`
      insert into partner_tour_notice (job_id, partner_id, days, until, mail_next_at)
      select j.id, j.partner_id, ${t.days}::int, j.result_expires_at, ${at}::timestamptz
      from trial_jobs j join partners p on p.id = j.partner_id
      where j.partner_id is not null and j.status = 'done' and j.partner_revoked_at is null and not p.stopped
        and j.result_expires_at > ${at}::timestamptz + make_interval(days => ${t.lower}::int)
        and j.result_expires_at <= ${at}::timestamptz + make_interval(days => ${t.days}::int)
      on conflict do nothing returning id`);
    n += got.length;
  }
  return n;
}

type Row = { id: string; until: string; live: boolean; mail_attempts: number };
const inIds = (ids: string[]): SQL => sql`(${sql.join(ids.map((i) => sql`${i}::bigint`), sql`, `)})`;

/** Раз в минуту (таймер сигналов): поставить созревшее в очередь и отправить письма. Аренда строк группы одним `update … returning` — два запуска одно письмо не шлют. */
export async function flushTourMails(now = new Date(), send: Mailer = sendLeadEmail, env: Env = process.env, limit = 20): Promise<TourFlush> {
  const r: TourFlush = { queued: 0, sent: 0, retried: 0, failed: 0, noEmail: 0, off: 0 };
  if (!partnerApiOn(env as NodeJS.ProcessEnv)) return r;
  r.queued = await queueTourNotices(now);
  const at = now.toISOString();
  const groups = await rows<{ partner_id: string; days: number }>(sql`
    select partner_id, days from partner_tour_notice where mail_status = 'pending' and mail_next_at <= ${at}::timestamptz
    group by partner_id, days order by min(id) limit ${limit}`);
  const mark = (ids: string[], s: SQL) => db().execute(sql`update partner_tour_notice set ${s} where id in ${inIds(ids)}`);
  for (const g of groups) {
    const got = await rows<Row>(sql`
      with c as (
        update partner_tour_notice n set mail_next_at = ${new Date(now.getTime() + LEASE_MS).toISOString()}::timestamptz
        where n.partner_id = ${g.partner_id} and n.days = ${g.days} and n.mail_status = 'pending' and n.mail_next_at <= ${at}::timestamptz
        returning n.id, n.job_id, n.until, n.mail_attempts)
      select c.id::text, to_char(c.until at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as until, c.mail_attempts,
        coalesce(j.status = 'done' and j.partner_revoked_at is null and j.result_expires_at = c.until and j.result_expires_at > ${at}::timestamptz, false) as live
      from c left join trial_jobs j on j.id = c.job_id order by c.until`);
    if (got.length === 0) continue;   // группу уже взял другой запуск
    const dead = got.filter((x) => !x.live).map((x) => x.id);
    if (dead.length) {   // продлили, сняли или срок вышел, пока письмо ждало, — предупреждать не о чем
      r.off += dead.length;
      await mark(dead, sql`mail_status = 'off'`);
    }
    const live = got.filter((x) => x.live);
    if (live.length === 0) continue;
    const ids = live.map((x) => x.id);
    const [p] = await rows<{ email: string | null; name: string; stopped: boolean }>(sql`select email, name, stopped from partners where id = ${g.partner_id}`);
    if (!p || p.stopped) {
      r.off += ids.length;
      await mark(ids, sql`mail_status = 'off'`);
      continue;
    }
    if (!p.email) {
      r.noEmail += ids.length;
      await mark(ids, sql`mail_status = 'no_email'`);
      continue;
    }
    const m = tourMail(p.name, g.days, live.length, live[0]!.until);
    const ok = await send(p.email, m.subject, m.text).catch(() => false);
    const tries = Math.max(...live.map((x) => x.mail_attempts)) + 1;
    if (ok) {
      r.sent++;
      await mark(ids, sql`mail_status = 'sent', sent_at = ${at}::timestamptz, mail_attempts = ${tries}`);
    } else if (tries > MAIL_BACKOFF_MIN.length) {
      r.failed++;
      await mark(ids, sql`mail_status = 'failed', mail_attempts = ${tries}`);
    } else {
      r.retried++;
      await mark(ids, sql`mail_attempts = ${tries}, mail_next_at = ${new Date(now.getTime() + MAIL_BACKOFF_MIN[tries - 1]! * 60_000).toISOString()}::timestamptz`);
    }
  }
  return r;
}
