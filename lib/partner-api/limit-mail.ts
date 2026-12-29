// Письма партнёру об остатке (план partner-api-01 § «Лимит — как считается»; П2; с Z134 — «по темпу», Приложение № 2 п. 9): когда при среднем расходе за 30 дней
// остатка хватит менее чем на 14 и менее чем на 3 дня, письмо на почту партнёра; ноль — «лимит исчерпан». Не больше 3 писем в календарный месяц на партнёра (`SUB_TERMS.mailsPerMonth`).
// Копия владельцу — `PARTNER_LIMIT_COPY_TO` (ответ 4851 на ❓309 — пока да).
// Повод — строки `partner_webhook_outbox` (`limit.low` / `limit.exhausted`, ставит резерв в своей транзакции, `lib/partner-api/pace.ts`),
// у них своя отметка письма `mail_status`: письмо и вебхук идут независимо, сбой одного не держит другое.
// Почта — `lib/leads/mailer.ts` (SMTP из env службы); повторы 1, 5, 15, 60 мин, потом `failed`. Переключатель `partners.low_mail` выкл — не шлём (ни «мало», ни «исчерпан»).

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { sendLeadEmail } from "@/lib/leads/mailer";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { rows } from "@/lib/trial/sql";
import { SUB_TERMS } from "@/lib/subscription/terms";
import { NO_CONTRACT_TEXT } from "@/lib/lk/limit-view";
import { dogovorOf } from "@/lib/partner/dogovor";

type Env = Record<string, string | undefined>;
export type Mailer = (to: string, subject: string, text: string) => Promise<boolean>;
export type MailFlush = { sent: number; retried: number; failed: number; noEmail: number };

export const MAIL_BACKOFF_MIN = [1, 5, 15, 60] as const;
const LEASE_MS = 2 * 60_000;

/** Текст письма. Без следов способа и внутренних слов: остаток, сколько было пополнено, что будет дальше. */
export function limitMail(type: "limit.low" | "limit.exhausted", name: string, remaining: number, lastTopup: number, pace?: { thresholdDays?: number; perDay?: number }, needContract = false): { subject: string; text: string } {
  // Z177-n46: нет договора — счёт не выставить (то же `dogovorOf`, что отказ no_contract): вместо «оформите Пакет» — «после договора, к менеджеру»
  const topup = needContract ? `${NO_CONTRACT_TEXT.ru} Можно ответить на это письмо.` : null;
  if (type === "limit.low") {
    // «по темпу» (Приложение № 2, п. 9): при среднем расходе за 30 дней остатка хватит менее чем на 14 (или 3) дней
    const days = pace?.thresholdDays ?? SUB_TERMS.lowDays;
    const perDay = pace?.perDay ? ` (около ${new Intl.NumberFormat("ru-RU", { maximumFractionDigits: 1 }).format(pace.perDay)} в сутки)` : "";
    return {
      subject: `remont-lab: остаток ${remaining} — хватит менее чем на ${days} дн.`,
      text: `Здравствуйте!\n\nУ «${name}» осталось планировок: ${remaining}. При вашем среднем расходе за последние ${SUB_TERMS.paceWindowDays} дней${perDay} этого хватит менее чем на ${days} дн.\n`
        + (topup ? `Чтобы планировки принимались без перерыва, пополните лимит. ${topup}\n` : `Чтобы планировки принимались без перерыва, пополните лимит: ответьте на это письмо или оформите Пакет в кабинете.\n`)
        + `Эти справочные уведомления (не больше ${SUB_TERMS.mailsPerMonth} в месяц) можно отключить в личном кабинете.\n\nremont-lab`,
    };
  }
  return {
    subject: "remont-lab: пакет планировок исчерпан",
    text: `Здравствуйте!\n\nУ «${name}» закончился пакет планировок: новые планировки не принимаются (ответ 402 «limit_exhausted»).\n`
      + `Уже принятые доделаем. ${topup ?? "Пополнить лимит — ответьте на это письмо."}\n\nremont-lab`,
  };
}

type Due = { id: number; type: "limit.low" | "limit.exhausted"; payload: { remaining?: number; lastTopup?: number; thresholdDays?: number; perDay?: number }; mail_attempts: number;
  email: string | null; name: string; low_mail: boolean; partner_id: string; month_sent: number; month_key: string; contract_no: string | null; contract_date: string | null };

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
      returning o.id, o.type, o.payload, o.mail_attempts, o.partner_id, o.created_at)
    select c.id, c.type, c.payload, c.mail_attempts, p.email, p.name, p.low_mail, c.partner_id, p.contract_no, to_char(p.contract_date, 'YYYY-MM-DD') as contract_date,
      -- уже отправлено в тот же календарный месяц (по Москве): больше SUB_TERMS.mailsPerMonth в месяц не шлём
      (select count(*)::int from partner_webhook_outbox m where m.partner_id = c.partner_id and m.type in ('limit.low', 'limit.exhausted') and m.mail_status = 'sent'
        and date_trunc('month', m.created_at at time zone 'Europe/Moscow') = date_trunc('month', c.created_at at time zone 'Europe/Moscow')) as month_sent,
      to_char(c.created_at at time zone 'Europe/Moscow', 'YYYY-MM') as month_key
    from c join partners p on p.id = c.partner_id order by c.id`);
  const mark = (id: number, s: SQL) => db().execute(sql`update partner_webhook_outbox set ${s} where id = ${id}`);
  const copyTo = (env.PARTNER_LIMIT_COPY_TO ?? "").trim();
  const sent = new Map<string, number>();   // уже отправленные в этом запуске: в запросе их ещё нет
  for (const d of due) {
    if ((d.type as string) === "limit.unusual") {   // Z152-n2: письмо про суточный потолок снято (потолка нет); старая строка в очереди — без письма, иначе ушёл бы текст «пакет исчерпан»
      await mark(d.id, sql`mail_status = 'off'`);
      continue;
    }
    if (!d.low_mail) {   // уведомления об остатке выключены (кабинет «Админ», окно пакета; у партнёра — «Подписка» → «Уведомления»): ни «хватит менее чем на…», ни «исчерпан»
      await mark(d.id, sql`mail_status = 'off'`);
      continue;
    }
    if (d.month_sent + (sent.get(d.partner_id + d.month_key) ?? 0) >= SUB_TERMS.mailsPerMonth) {   // не больше 3 писем в календарный месяц на партнёра (Приложение № 2, п. 9; `SUB_TERMS.mailsPerMonth`)
      await mark(d.id, sql`mail_status = 'off'`);
      continue;
    }
    if (!d.email) {
      r.noEmail++;
      await mark(d.id, sql`mail_status = 'no_email'`);
      continue;
    }
    const m = limitMail(d.type, d.name, d.payload.remaining ?? 0, d.payload.lastTopup ?? 0, d.payload, dogovorOf(d.contract_no, d.contract_date) === null);
    const ok = await send(d.email, m.subject, m.text).catch(() => false);
    if (ok) {
      r.sent++;
      sent.set(d.partner_id + d.month_key, (sent.get(d.partner_id + d.month_key) ?? 0) + 1);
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
