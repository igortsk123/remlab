// Письмо со ссылкой входа в кабинет партнёра (текст — plan-koda.md § «Письма»). Отправка — общий `lib/leads/mailer.ts` (SMTP из env службы);
// шаблоны писем кабинета живут здесь, чтобы «лимит» и «вход» не разъезжались по тону.

import { sendLeadEmail } from "@/lib/leads/mailer";

export type Mailer = (to: string, subject: string, text: string) => Promise<boolean>;

/** Срок ссылки входа, минут (в письме и в базе — одно число). */
export const LOGIN_LINK_MINUTES = 15;

export function loginLinkMail(url: string): { subject: string; text: string } {
  return {
    subject: "Вход в кабинет RemLab",
    text: `Здравствуйте!\n\nВаша ссылка для входа в кабинет RemLab:\n${url}\n\n`
      + `Она действует ${LOGIN_LINK_MINUTES} минут и сработает один раз. Если вы не просили — просто не открывайте.\n\nКоманда RemLab`,
  };
}

/** Отправить ссылку входа. false — письмо не ушло (нет настроек почты или сбой): кабинет об этом не говорит, человек запросит ещё раз. */
export async function sendLoginLinkMail(to: string, url: string, mailer: Mailer = sendLeadEmail): Promise<boolean> {
  const m = loginLinkMail(url);
  return mailer(to, m.subject, m.text);
}
