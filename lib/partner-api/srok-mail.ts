// Письма «пакет сгорит» (Z134, договор п. 2.5.1: предупредить не позднее чем за 30 дней). Очередь — `partner_limit_notice` (одна строка на пакет, ставит `srok.ts:queueNotices`
// ровно когда до сгорания ≤ 30 дней и в пакете что-то осталось). Правила: письмо уходит на почту партнёра, если в кабинете не выключено «писать партнёру» (`partners.low_mail`,
// как в Прил. 2), и не больше `NOTICE_PER_MONTH` (2) таких писем в календарный месяц по Москве; сверх — строка `capped` (в кабинете «N планировок сгорят ДД.ММ» остаётся).
// Остаток пакета проверяется в момент отправки: успели израсходовать — письмо не нужно (`off`). Повторы 1, 5, 15, 60 мин — как у писем о лимите; почта — `lib/leads/mailer.ts`.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { sendLeadEmail } from "@/lib/leads/mailer";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { MAIL_BACKOFF_MIN, type Mailer } from "@/lib/partner-api/limit-mail";
import { NOTICE_PER_MONTH, PACKS, dateRu } from "@/lib/partner-api/srok";
import { plan } from "@/lib/lk/limit-view";
import { rows } from "@/lib/trial/sql";

type Env = Record<string, string | undefined>;
export type NoticeFlush = { sent: number; retried: number; failed: number; noEmail: number; off: number; capped: number };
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

type Due = { id: number; partner_id: string; pack_id: string; mail_attempts: number; email: string | null; name: string; low_mail: boolean;
  expires_at: string; pack_at: string; left: number; month_sent: number };

/** Раз в минуту (таймер сигналов): созревшие письма «пакет сгорит». Аренда строк (SKIP LOCKED) — два запуска одно письмо не шлют. */
export async function flushSrokMails(now = new Date(), send: Mailer = sendLeadEmail, env: Env = process.env, limit = 20): Promise<NoticeFlush> {
  const r: NoticeFlush = { sent: 0, retried: 0, failed: 0, noEmail: 0, off: 0, capped: 0 };
  if (!partnerApiOn(env as NodeJS.ProcessEnv)) return r;
  const due = await rows<Due>(sql`with pick as (
      select id from partner_limit_notice where mail_status = 'pending' and mail_next_at <= ${now.toISOString()} order by id limit ${limit} for update skip locked),
    c as (
      update partner_limit_notice n set mail_next_at = ${new Date(now.getTime() + LEASE_MS).toISOString()}
      from pick where n.id = pick.id returning n.id, n.partner_id, n.pack_id, n.mail_attempts, n.expires_at)
    select c.id, c.partner_id, c.pack_id::text, c.mail_attempts, p.email, p.name, p.low_mail,
      to_char(c.expires_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as expires_at,
      to_char(k.created_at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"') as pack_at,
      coalesce(k.left, 0) as left,
      (select count(*) from partner_limit_notice m where m.partner_id = c.partner_id and m.mail_status = 'sent'
        and to_char(m.sent_at at time zone 'Europe/Moscow', 'YYYY-MM') = to_char(${now.toISOString()}::timestamptz at time zone 'Europe/Moscow', 'YYYY-MM'))::int as month_sent
    from c join partners p on p.id = c.partner_id
    left join (${PACKS(sql`true`)}) k on k.id = c.pack_id order by c.id`);
  const mark = (id: number, s: SQL) => db().execute(sql`update partner_limit_notice set ${s} where id = ${id}`);
  const batch = new Map<string, number>();   // уже ушло в этой же пачке: потолок считаем и по ним, а не только по базе
  for (const d of due) {
    if (!d.low_mail || d.left <= 0) {   // письма выключены в кабинете, либо пакет уже израсходован
      r.off++;
      await mark(d.id, sql`mail_status = 'off'`);
      continue;
    }
    if (d.month_sent + (batch.get(d.partner_id) ?? 0) >= NOTICE_PER_MONTH) {
      r.capped++;
      await mark(d.id, sql`mail_status = 'capped'`);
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
      batch.set(d.partner_id, (batch.get(d.partner_id) ?? 0) + 1);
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
