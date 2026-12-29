// Ответ клиенту письмом (П7): SMTP Яндекса, ящик palmarius.ru@yandex.ru (временно, решение владельца;
// брендовый ящик позже). Значения — ТОЛЬКО в /opt/remlab/.env; без них — no-op (деградация).
// Вложения (Z177-n49 д, решение владельца TG 367) — необязательный 4-й аргумент: счёт подписки уходит PDF-файлом.
// Вход (Z177-n68, владелец TG 603): через вход Яндекса (OAuth2), пароля приложения нет. Важнее пароля, если заданы:
//   LEADS_SMTP_OAUTH_USER (адрес ящика) и либо LEADS_SMTP_OAUTH_ACCESS_TOKEN (готовый токен),
//   либо пара-тройка LEADS_SMTP_OAUTH_CLIENT_ID + LEADS_SMTP_OAUTH_CLIENT_SECRET + LEADS_SMTP_OAUTH_REFRESH_TOKEN (nodemailer сам обновляет токен у Яндекса).
// Неполный OAuth — не OAuth: идёт прежний вход LEADS_SMTP_USER/PASS; нет ничего — тихий отказ. Значения нигде не печатаются.

import nodemailer from "nodemailer";

export type MailAttachment = { filename: string; content: Buffer; contentType: string };

const YANDEX_TOKEN_URL = "https://oauth.yandex.ru/token";

type Login = { user: string; auth: Record<string, string> };

/** Как входить в почту: OAuth2 (токен, потом refresh), иначе логин-пароль, иначе null (почты нет). */
function login(env: NodeJS.ProcessEnv): Login | null {
  const user = env.LEADS_SMTP_OAUTH_USER;
  if (user) {
    const accessToken = env.LEADS_SMTP_OAUTH_ACCESS_TOKEN;
    if (accessToken) return { user, auth: { type: "OAuth2", user, accessToken } };
    const clientId = env.LEADS_SMTP_OAUTH_CLIENT_ID;
    const clientSecret = env.LEADS_SMTP_OAUTH_CLIENT_SECRET;
    const refreshToken = env.LEADS_SMTP_OAUTH_REFRESH_TOKEN;
    if (clientId && clientSecret && refreshToken) {
      return { user, auth: { type: "OAuth2", user, clientId, clientSecret, refreshToken, accessUrl: YANDEX_TOKEN_URL } };
    }
  }
  const pass = env.LEADS_SMTP_PASS;
  const plain = env.LEADS_SMTP_USER;
  return plain && pass ? { user: plain, auth: { user: plain, pass } } : null;
}

export async function sendLeadEmail(to: string, subject: string, text: string, attachments?: MailAttachment[]): Promise<boolean> {
  const l = login(process.env);
  if (!l || !to) return false;
  try {
    const transport = nodemailer.createTransport({
      host: process.env.LEADS_SMTP_HOST || "smtp.yandex.ru",
      port: Number(process.env.LEADS_SMTP_PORT || 465),
      secure: true,
      auth: l.auth,
    });
    await transport.sendMail({ from: `remont-lab <${l.user}>`, to, subject, text, ...(attachments?.length ? { attachments } : {}) });
    return true;
  } catch {
    return false;                                  // причину не печатаем: в тексте ошибки входа бывают значения
  }
}
