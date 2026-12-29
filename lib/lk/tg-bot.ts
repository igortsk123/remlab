// Телеграм-бот кабинета партнёра: присылает коды для входа и знакомится с номером. Токен бота и секрет вебхука — только в окружении сервера:
// `LK_TG_TOKEN` (токен от BotFather), `LK_TG_BOT` (имя бота без «@»; нет — Remlabenter_bot), `LK_TG_WEBHOOK_SECRET` (секрет заголовка вебхука).
// Нет токена — бот выключен, вход работает по постоянному коду. Telegram не даёт боту писать первым: человек открывает бота, жмёт Start
// и делится СВОИМ номером кнопкой — так бот узнаёт чат для этого номера (чужой контакт не принимаем) и сразу присылает код входа (Z177-n53).

import { appendFile, mkdir } from "node:fs/promises";
import { dirname } from "node:path";
import { adminPhones, issueAdminCode } from "@/lib/admin/login";
import { TG_CODE_MINUTES, bindTgContact, issueTgCode, tgPhoneOfChat, type IssueOutcome, type Sender } from "@/lib/lk/login-code";
import { LK_BOT_NAME } from "@/lib/lk/bot-name";
import { normalizePhone } from "@/lib/lk/phone";

const API = "https://api.telegram.org";

export const lkTgToken = (): string => process.env.LK_TG_TOKEN ?? "";
export const lkTgBotName = (): string => (process.env.LK_TG_BOT ?? "").trim().replace(/^@/, "") || LK_BOT_NAME;
export const lkTgSecret = (): string => process.env.LK_TG_WEBHOOK_SECRET ?? "";

/** Закрытый стенд (контейнер без выхода наружу, Z148): `LK_TG_OUTBOX` — файл, куда сервер кладёт исходящие сообщения боту строками JSON; наружу их отправляет мост на машине
 *  (`infra/test-env/lk-tg-most.py`), токена бота в контейнере нет. Задан — главнее токена. На проде переменной нет. */
export const lkTgOutbox = (): string => (process.env.LK_TG_OUTBOX ?? "").trim();

/** Ссылка «открыть бота» для экрана входа; null — бот не настроен. */
export const lkTgLink = (): string | null => (lkTgToken() || lkTgOutbox() ? `https://t.me/${lkTgBotName()}?start=lk` : null);

/** Отправка сообщения ботом; null — бот не настроен. */
export function lkTgSender(): Sender | null {
  const outbox = lkTgOutbox();
  if (outbox) {
    return async (chatId, text, markup) => {
      try {
        await mkdir(dirname(outbox), { recursive: true });
        await appendFile(outbox, `${JSON.stringify({ chat_id: chatId, text, ...(markup ? { reply_markup: markup } : {}) })}\n`, { mode: 0o600 });
        return true;
      } catch {
        return false;
      }
    };
  }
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


/** Названия кнопок сайта (`components/lk/LoginForm.tsx`) — в текстах бота ровно они: владелец искал кнопку без слов «в Телеграме», такой нет (Z177-n53, TG 399). */
const SITE_BUTTON = "«Получить код в Телеграме»";
/** Адрес клиента для бота: у вебхука его нет — пара «человек + адрес» не закрывается, но суточное закрытие сотрудника действует (`isLocked`). */
const BOT_IP = "tg-bot";

const codeText = (head: string) => (code: string) =>
  `${head} Ваш код для входа: ${code}\nВведите его на сайте — он действует ${TG_CODE_MINUTES} минут.\nОкно входа закрыли? Откройте сайт и нажмите ${SITE_BUTTON}.`;
const adminCodeText = (head: string) => (code: string) =>
  `${head} Ваш код для входа в «Админ»: ${code}\nВведите его на сайте — он действует ${TG_CODE_MINUTES} минут.\nОкно входа закрыли? Откройте сайт и нажмите ${SITE_BUTTON}.`;

/**
 * Выпустить код по номеру человека: номер в `ADMIN_PHONES` — код входа в «Админ» (`issueAdminCode`, тот же путь, что у кнопки на сайте); иначе — сотруднику кабинета (`issueTgCode`).
 * Номер и администратор, и сотрудник — ОДИН код, админский (как в `/api/lk/login/verify`, где админский вход приоритетнее). Исход «не ушёл» для бота один и тот же при любой причине.
 */
function issueCodeFor(phone: string, send: Sender, head: string): Promise<IssueOutcome> {
  return adminPhones().has(phone)
    ? issueAdminCode(phone, send, BOT_IP, adminCodeText(head), HIDE)
    : issueTgCode(phone, send, BOT_IP, codeText(head), HIDE);
}

/** Код не ушёл: нет сотрудника с доступом, вход закрыт, бот без ключа или код только что слали. Одно и то же для всех причин — по тексту не видно, какая. */
const noCodeText = (head: string) =>
  `${head}\nКод придёт сюда, когда вы нажмёте ${SITE_BUTTON} на сайте. Если код уже приходил — он выше в этом чате.`;

/**
 * Разобрать сообщение боту.
 * • Свой контакт (`user_id` совпал) → запомнить номер и СРАЗУ выпустить код тем же путём, что кнопка на сайте (`issueTgCode`: лимит раз в минуту, живых кодов не больше трёх);
 *   нет сотрудника с доступом — нейтральное «Номер запомнили» без кода и без слов «такого номера нет». Чужой контакт — отказ, ничего не запоминаем.
 * • /start из уже подключённого чата → номер не просим: то же, что выше, по запомненному номеру. Новый чат → просим поделиться номером.
 * • Остальное — подсказка.
 */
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
    const out = await issueCodeFor(phone, send, "Готово.");
    if (out !== "issued") await send(chat.id, noCodeText("Готово. Номер запомнили."), HIDE);
    return;
  }
  if (typeof m.text === "string" && m.text.startsWith("/start")) {
    const phone = await tgPhoneOfChat(chat.id);
    if (phone) {
      const out = await issueCodeFor(phone, send, "Вы подключены.");
      if (out !== "issued") await send(chat.id, noCodeText("Вы подключены."), HIDE);
      return;
    }
    await send(chat.id, "Это бот кабинета партнёра RemLab: он присылает коды для входа. Нажмите «Поделиться номером» внизу экрана — номер должен совпадать с тем, который вы дали нам при подключении.", SHARE);
    return;
  }
  await send(chat.id, `Коды для входа приходят сюда, когда вы нажимаете ${SITE_BUTTON} на сайте. Чтобы подключить номер, отправьте /start.`);
}
