// Телеграм-бот кабинета партнёра: присылает коды для входа и знакомится с номером. Токен бота и секрет вебхука — только в окружении сервера:
// `LK_TG_TOKEN` (токен от BotFather), `LK_TG_BOT` (имя бота без «@»; нет — Remlabenter_bot), `LK_TG_WEBHOOK_SECRET` (секрет заголовка вебхука).
// Нет токена — бот выключен, вход работает по постоянному коду. Telegram не даёт боту писать первым: человек открывает бота, жмёт Start
// и делится СВОИМ номером кнопкой — так бот узнаёт чат для этого номера (чужой контакт не принимаем).

import { bindTgContact, type Sender } from "@/lib/lk/login-code";
import { LK_BOT_NAME } from "@/lib/lk/bot-name";
import { normalizePhone } from "@/lib/lk/phone";

const API = "https://api.telegram.org";

export const lkTgToken = (): string => process.env.LK_TG_TOKEN ?? "";
export const lkTgBotName = (): string => (process.env.LK_TG_BOT ?? "").trim().replace(/^@/, "") || LK_BOT_NAME;
export const lkTgSecret = (): string => process.env.LK_TG_WEBHOOK_SECRET ?? "";

/** Ссылка «открыть бота» для экрана входа; null — бот не настроен. */
export const lkTgLink = (): string | null => (lkTgToken() ? `https://t.me/${lkTgBotName()}?start=lk` : null);

/** Отправка сообщения ботом; null — бот не настроен. */
export function lkTgSender(): Sender | null {
  const token = lkTgToken();
  if (!token) return null;
  return async (chatId, text, markup) => {
    try {
      const res = await fetch(`${API}/bot${token}/sendMessage`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ chat_id: chatId, text, ...(markup ? { reply_markup: markup } : {}) }),
        signal: AbortSignal.timeout(10_000),
      });
      const j = (await res.json().catch(() => null)) as { ok?: boolean } | null;
      return !!j?.ok;
    } catch {
      return false;
    }
  };
}

const SHARE = { keyboard: [[{ text: "Поделиться номером", request_contact: true }]], resize_keyboard: true, one_time_keyboard: true };
const HIDE = { remove_keyboard: true };

type Update = {
  message?: {
    text?: string;
    chat?: { id?: number; type?: string };
    from?: { id?: number };
    contact?: { phone_number?: string; user_id?: number };
  };
};

/** Разобрать сообщение боту: /start → просьба поделиться номером; свой контакт → запомнить номер; остальное — подсказка. */
export async function handleLkUpdate(raw: unknown, send: Sender): Promise<void> {
  const m = (raw as Update | null)?.message;
  const chat = m?.chat;
  if (!m || chat?.type !== "private" || typeof chat.id !== "number") return;
  if (m.contact) {
    const phone = normalizePhone(m.contact.phone_number);
    if (!phone || m.contact.user_id !== m.from?.id) {
      await send(chat.id, "Поделитесь своим номером кнопкой «Поделиться номером» внизу экрана.", SHARE);
      return;
    }
    await bindTgContact(phone, chat.id);
    await send(chat.id, "Готово. Вернитесь на сайт и нажмите «Получить код» — код придёт сюда.", HIDE);
    return;
  }
  if (typeof m.text === "string" && m.text.startsWith("/start")) {
    await send(chat.id, "Это бот кабинета партнёра RemLab: он присылает коды для входа. Нажмите «Поделиться номером» внизу экрана — номер должен совпадать с тем, который вы дали нам при подключении.", SHARE);
    return;
  }
  await send(chat.id, "Коды для входа приходят сюда, когда вы нажимаете «Получить код» на сайте. Чтобы подключить номер, отправьте /start.");
}
