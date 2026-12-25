// Письма партнёру о лимите (план partner-api-01 § «Лимит — как считается»; П2): остаток перешёл 15 % последнего пополнения — письмо
// на почту партнёра, ноль — «лимит истёк». Копия владельцу — `PARTNER_LIMIT_COPY_TO` (ответ 4851 на ❓309 — пока да).
// Повод — те же строки `partner_webhook_outbox` (`limit.low` / `limit.exhausted`, ставит резерв в своей транзакции, одно на пополнение),
// у них своя отметка письма `mail_status`: письмо и вебхук идут независимо, сбой одного не держит другое.
// Почта — `lib/leads/mailer.ts` (SMTP из env службы); повторы 1, 5, 15, 60 мин, потом `failed`. Выключатель выкл — не шлём.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { sendLeadEmail } from "@/lib/leads/mailer";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { rows } from "@/lib/trial/sql";

type Env = Record<string, string | undefined>;
export type Mailer = (to: string, subject: string, text: string) => Promise<boolean>;
export type MailFlush = { sent: number; retried: number; failed: number; noEmail: number };

export const MAIL_BACKOFF_MIN = [1, 5, 15, 60] as const;
const LEASE_MS = 2 * 60_000;

/** Текст письма. Без следов способа и внутренних слов: остаток, сколько было пополнено, что будет дальше. */
export function limitMail(type: "limit.low" | "limit.exhausted" | "limit.unusual", name: string, remaining: number, lastTopup: number): { subject: string; text: string } {
  if (type === "limit.unusual") {   // для этого сообщения `remaining` — принято сегодня, `lastTopup` — суточный потолок
    return {
      subject: `remont-lab: сегодня принято ${remaining} из ${lastTopup} планировок`,
      text: `Здравствуйте!\n\nУ «${name}» сегодня принято ${remaining} планировок из ${lastTopup} — суточного потолка. Когда он кончится, новые планировки до полуночи по Москве не принимаются (ответ 429 «daily_cap»).\n`
        + `Если это не вы — отзовите ключ в кабинете. Если нужен потолок выше — ответьте на это письмо.\n\nremont-lab`,
    };
  }
  if (type === "limit.low") {
    return {
      subject: `remont-lab: осталось ${remaining} из ${lastTopup} планировок`,
      text: `Здравствуйте!\n\nУ «${name}» осталось ${remaining} из ${lastTopup} планировок в пакете — 15 % или меньше.\n`
        + `Чтобы планировки принимались без перерыва, пополните лимит: ответьте на это письмо.\n\nremont-lab`,
    };
  }
  return {
    subject: "remont-lab: пакет планировок исчерпан",
    text: `Здравствуйте!\n\nУ «${name}» закончился пакет планировок: новые планировки не принимаются (ответ 402 «limit_exhausted»).\n`
      + `Уже принятые доделаем. Пополнить лимит — ответьте на это письмо.\n\nremont-lab`,
  };
}

type Due = { id: number; type: "limit.low" | "limit.exhausted" | "limit.unusual"; payload: { remaining?: number; lastTopup?: number; usedToday?: number; dailyCap?: number }; mail_attempts: number;
  email: string | null; name: string; low_mail: boolean };

/** Раз в минуту (таймер сигналов): созревшие письма о лимите. Аренда строк (SKIP LOCKED) — два запуска одно письмо не шлют. */
export async function flushPartnerMails(now = new Date(), send: Mailer = sendLeadEmail, env: Env = process.env, limit = 20): Promise<MailFlush> {
  const r: MailFlush = { sent: 0, retried: 0, failed: 0, noEmail: 0 };
  if (!partnerApiOn(env as NodeJS.ProcessEnv)) return r;
  const due = await rows<Due>(sql`with pick as (
      select id from partner_webhook_outbox where mail_status = 'pending' and mail_next_at <= ${now.toISOString()}
        order by id limit ${limit} for update skip locked),
    c as (
      update partner_webhook_outbox o set mail_next_at = ${new Date(now.getTime() + LEASE_MS).toISOString()}
      from pick where o.id = pick.id
      returning o.id, o.type, o.payload, o.mail_attempts, o.partner_id)
    select c.id, c.type, c.payload, c.mail_attempts, p.email, p.name, p.low_mail from c join partners p on p.id = c.partner_id order by c.id`);
  const mark = (id: number, s: SQL) => db().execute(sql`update partner_webhook_outbox set ${s} where id = ${id}`);
  const copyTo = (env.PARTNER_LIMIT_COPY_TO ?? "").trim();
  for (const d of due) {
    if (d.type === "limit.low" && !d.low_mail) {   // переключатель «Написать партнёру при 15 %» выключен владельцем (кабинет «Админ», окно пакета)
      await mark(d.id, sql`mail_status = 'off'`);
      continue;
    }
    if (!d.email) {
      r.noEmail++;
      await mark(d.id, sql`mail_status = 'no_email'`);
      continue;
    }
    const m = d.type === "limit.unusual" ? limitMail(d.type, d.name, d.payload.usedToday ?? 0, d.payload.dailyCap ?? 0) : limitMail(d.type, d.name, d.payload.remaining ?? 0, d.payload.lastTopup ?? 0);
    const ok = await send(d.email, m.subject, m.text).catch(() => false);
    if (ok) {
      r.sent++;
      await mark(d.id, sql`mail_status = 'sent', mail_attempts = ${d.mail_attempts + 1}`);
      if (copyTo) await send(copyTo, `[копия] ${m.subject}`, `Партнёр: ${d.name} <${d.email}>\n\n${m.text}`).catch(() => false);   // копия — без повторов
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
