// Письма «пакет сгорит» (Z134, договор п. 2.5.1: предупредить не позднее чем за 30 дней). Очередь — `partner_limit_notice` (одна строка на пакет, ставит `srok.ts:queueNotices`
// ровно когда до сгорания ≤ 30 дней и в пакете что-то осталось). Это ЮРИДИЧЕСКОЕ уведомление, не справочное (владелец, 25.12): письмо уходит ВСЕГДА, раз на пакет, на почту партнёра —
// выключатель «писать партнёру» (`partners.low_mail`) его не гасит и в лимит «≤ 2 уведомлений в месяц» оно не входит. Не уходит только если письмо бессмысленно:
// к моменту отправки в пакете уже ничего нет (`off`) или у партнёра нет почты (`no_email`; строка в кабинете остаётся).
// Повторы 1, 5, 15, 60 мин — как у писем о лимите; почта — `lib/leads/mailer.ts`.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { sendLeadEmail } from "@/lib/leads/mailer";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { MAIL_BACKOFF_MIN, type Mailer } from "@/lib/partner-api/limit-mail";
import { PACKS, dateRu } from "@/lib/partner-api/srok";
import { plan } from "@/lib/lk/limit-view";
import { rows } from "@/lib/trial/sql";

type Env = Record<string, string | undefined>;
export type NoticeFlush = { sent: number; retried: number; failed: number; noEmail: number; off: number };
const LEASE_MS = 2 * 60_000;

/** Текст письма: сколько планировок, когда сгорят, что сделать. Без внутренних слов. */
export function srokMail(name: string, qty: number, expiresAt: string, packAt: string): { subject: string; text: string } {
  const when = dateRu(expiresAt);
  return {
    subject: `remont-lab: ${plan(qty)} ${qty === 1 ? "сгорит" : "сгорят"} ${when}`,
    text: `Здравствуйте!\n\nУ «${name}» ${qty === 1 ? "сгорит" : "сгорят"} ${when} ${plan(qty)} из пакета, зачисленного ${dateRu(packAt)}: пакет действует 12 месяцев с даты зачисления, `
      + `неиспользованные планировки по истечении срока сгорают (п. 2.5.1 договора).\nЧтобы они не пропали, отправьте их в работу до этой даты.\n\nremont-lab`,
  };
}

type Due = { id: number; partner_id: string; pack_id: string; mail_attempts: number; email: string | null; name: string; expires_at: string; pack_at: string; left: number };

/** Раз в минуту (таймер сигналов): созревшие письма «пакет сгорит». Аренда строк (SKIP LOCKED) — два запуска одно письмо не шлют. */
export async function flushSrokMails(now = new Date(), send: Mailer = sendLeadEmail, env: Env = process.env, limit = 20): Promise<NoticeFlush> {
  const r: NoticeFlush = { sent: 0, retried: 0, failed: 0, noEmail: 0, off: 0 };
  if (!partnerApiOn(env as NodeJS.ProcessEnv)) return r;
  const due = await rows<Due>(sql`with pick as (
      select id from partner_limit_notice where mail_status = 'pending' and mail_next_at <= ${now.toISOString()} order by id limit ${limit} for update skip locked),
    c as (
      update partner_limit_notice n set mail_next_at = ${new Date(now.getTime() + LEASE_MS).toISOString()}
      from pick where n.id = pick.id returning n.id, n.partner_id, n.pack_id, n.mail_attempts, n.expires_at)
    select c.id, c.partner_id, c.pack_id::text, c.mail_attempts, p.email, p.name,
      to_char(c.expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as expires_at,
      to_char(k.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as pack_at,
      coalesce(k.left, 0) as left
    from c join partners p on p.id = c.partner_id
    left join (${PACKS(sql`true`)}) k on k.id = c.pack_id order by c.id`);
  const mark = (id: number, s: SQL) => db().execute(sql`update partner_limit_notice set ${s} where id = ${id}`);
  for (const d of due) {
    if (d.left <= 0) {   // пакет успели израсходовать — предупреждать не о чем
      r.off++;
      await mark(d.id, sql`mail_status = 'off'`);
      continue;
    }
    if (!d.email) {
      r.noEmail++;
      await mark(d.id, sql`mail_status = 'no_email'`);
      continue;
    }
    const m = srokMail(d.name, d.left, d.expires_at, d.pack_at);
    const ok = await send(d.email, m.subject, m.text).catch(() => false);
    if (ok) {
      r.sent++;
      await mark(d.id, sql`mail_status = 'sent', sent_at = ${now.toISOString()}, mail_attempts = ${d.mail_attempts + 1}, qty = ${d.left}`);
      continue;
    }
    const n = d.mail_attempts + 1;
    if (n > MAIL_BACKOFF_MIN.length) {
      r.failed++;
      await mark(d.id, sql`mail_status = 'failed', mail_attempts = ${n}`);
    } else {
      r.retried++;
      await mark(d.id, sql`mail_attempts = ${n}, mail_next_at = ${new Date(now.getTime() + MAIL_BACKOFF_MIN[n - 1]! * 60_000).toISOString()}`);
    }
  }
  return r;
}
