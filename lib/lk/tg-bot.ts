// Телеграм-бот кабинета партнёра: присылает коды для входа и знакомится с номером. Токен бота и секрет вебхука — только в окружении сервера:
// `LK_TG_TOKEN` (токен от BotFather), `LK_TG_BOT` (имя бота без «@»; нет — Remlabenter_bot), `LK_TG_WEBHOOK_SECRET` (секрет заголовка вебхука).
// Нет токена — бот выключен, вход работает по постоянному коду. Telegram не даёт боту писать первым: человек открывает бота, жмёт Start
// и делится СВОИМ номером кнопкой — так бот узнаёт чат для этого номера (чужой контакт не принимаем) и сразу присылает код входа (Z177-n53).
// Z177-n76 (владелец, TG 680/681/682): знакомому чату номер больше НЕ просим; сообщение — код в `<code>` (копируется по касанию) и кнопка-ссылка «Войти в кабинет» / «Войти в Админ»
// на одноразовую ссылку входа (`lib/lk/login-link.ts`); ссылки нет там, где нет адреса сайта (закрытый стенд без `APP_URL` — прод-адрес не подставляем).

import { appendFile, mkdir } from "node:fs/promises";
import { dirname } from "node:path";
import { adminPhones, issueAdminCode } from "@/lib/admin/login";
import { TG_CODE_MINUTES, bindTgContact, issueTgCode, tgPhonesOfChat, type CodeFormat, type IssueOpts, type IssueOutcome, type Sender } from "@/lib/lk/login-code";
import { LK_BOT_NAME } from "@/lib/lk/bot-name";
import { normalizePhone } from "@/lib/lk/phone";
import { SITE_ORIGIN, parseBase } from "@/lib/http/origin";

const API = "https://api.telegram.org";

export const lkTgToken = (): string => process.env.LK_TG_TOKEN ?? "";
export const lkTgBotName = (): string => (process.env.LK_TG_BOT ?? "").trim().replace(/^@/, "") || LK_BOT_NAME;
export const lkTgSecret = (): string => process.env.LK_TG_WEBHOOK_SECRET ?? "";

/** Закрытый стенд (контейнер без выхода наружу, Z148): `LK_TG_OUTBOX` — файл, куда сервер кладёт исходящие сообщения боту строками JSON; наружу их отправляет мост на машине
 *  (`infra/test-env/lk-tg-most.py`), токена бота в контейнере нет. Задан — главнее токена. На проде переменной нет. */
export const lkTgOutbox = (): string => (process.env.LK_TG_OUTBOX ?? "").trim();

/** Ссылка «открыть бота» для экрана входа; null — бот не настроен. */
export const lkTgLink = (): string | null => (lkTgToken() || lkTgOutbox() ? `https://t.me/${lkTgBotName()}?start=lk` : null);

/** Адрес сайта для кнопки-ссылки входа: `LK_LINK_BASE`, иначе `APP_URL` (стенд ставит свой, Z177-n24); ни того ни другого — на закрытом стенде (есть `LK_TG_OUTBOX`) кнопки нет,
 *  чтобы человек не ушёл на боевой сайт; на проде — основное имя сайта. */
export function lkLinkBase(env: NodeJS.ProcessEnv = process.env): string | null {
  const own = parseBase(env.LK_LINK_BASE) ?? parseBase(env.APP_URL);
  if (own) return own;
  return (env.LK_TG_OUTBOX ?? "").trim() ? null : SITE_ORIGIN;
}

/** Отправка сообщения ботом; null — бот не настроен. */
export function lkTgSender(): Sender | null {
  const outbox = lkTgOutbox();
  if (outbox) {
    return async (chatId, text, markup, opts) => {
      try {
        await mkdir(dirname(outbox), { recursive: true });
        await appendFile(outbox, `${JSON.stringify({ chat_id: chatId, text, ...(markup ? { reply_markup: markup } : {}), ...(opts?.html ? { parse_mode: "HTML" } : {}) })}\n`, { mode: 0o600 });
        return true;
      } catch {
        return false;
      }
    };
  }
  const token = lkTgToken();
  if (!token) return null;
  const post = async (chatId: number, text: string, markup: unknown, html: boolean): Promise<boolean> => {
    try {
      const res = await fetch(`${API}/bot${token}/sendMessage`, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ chat_id: chatId, text, ...(markup ? { reply_markup: markup } : {}), ...(html ? { parse_mode: "HTML" } : {}) }),
        signal: AbortSignal.timeout(10_000),
      });
      const j = (await res.json().catch(() => null)) as { ok?: boolean } | null;
      return !!j?.ok;
    } catch {
      return false;
    }
  };
  return async (chatId, text, markup, opts) => {
    const html = !!opts?.html;
    if (await post(chatId, text, markup, html)) return true;
    // Telegram может не принять кнопку-ссылку (закрытый/внутренний адрес стенда): код важнее — шлём его без кнопки, а ссылку — отдельной строкой текста (владелец TG 682: ссылка нужна в любом случае).
    const url = (markup as { inline_keyboard?: Array<Array<{ url?: string }>> } | undefined)?.inline_keyboard?.[0]?.[0]?.url;
    return url ? post(chatId, `${text}\nСсылка для входа: ${url}\nИли введите код на сайте.`, undefined, html) : false;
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
/** Человек сам нажал /start — ждать промежуток сайта (192 с, `LK_RESEND_SEC`) незачем; не чаще раза в 10 секунд. Бот запросов за 10 минут не считает (`takeCodeRequest` — только у кнопки сайта). */
export const TG_BOT_RESEND_SEC = 10;

/** Сообщение с кодом: код в `<code>` — касание копирует; срок и «никому» — одной строкой; кнопка-ссылка — на одноразовый вход. Ссылки нет — просим ввести код на сайте. */
const codeText = (admin: boolean) => (code: string, token: string | null) =>
  `${admin ? "Код для входа в «Админ»" : "Код для входа"}: <code>${code}</code>\nДействует ${TG_CODE_MINUTES} минут. Никому не сообщайте.${token && lkLinkBase() ? "" : "\nВведите его на сайте."}`;
/** Кнопка «Скопировать код» (Bot API `copy_text`, Z3489): копирование одним касанием вместо долгого нажатия на `<code>`. Под кнопкой-ссылкой — отдельной строкой, чтобы ссылка осталась первой кнопкой. */
export const COPY_CODE_BUTTON = "📋 Скопировать код";
const linkMarkup = (admin: boolean) => (token: string | null, code = "") => {
  const base = lkLinkBase();
  if (!(token && base)) return undefined;
  const rows: Array<Array<Record<string, unknown>>> = [[{ text: admin ? "Войти в Админ" : "Войти в кабинет", url: `${base}/lk/vhod/t/${token}` }]];
  if (code) rows.push([{ text: COPY_CODE_BUTTON, copy_text: { text: code } }]);
  return { inline_keyboard: rows };
};

/** Вид сообщения с кодом для кнопки сайта «Получить код в Телеграме»: тот же, что у бота (код копируется, кнопка-ссылка); промежуток между кодами — `LK_RESEND_SEC` (192 с), задаёт его `requestTgCode`. */
export const codeFormat = (admin: boolean): CodeFormat => ({ text: codeText(admin), markup: linkMarkup(admin), opts: { link: lkLinkBase() !== null, html: true } });

/**
 * Выпустить код по номеру человека: номер в `ADMIN_PHONES` — код входа в «Админ» (`issueAdminCode`, тот же путь, что у кнопки на сайте); иначе — сотруднику кабинета (`issueTgCode`).
 * Номер и администратор, и сотрудник — ОДИН код, админский (как в `/api/lk/login/verify`, где админский вход приоритетнее). Исход «не ушёл» для бота один и тот же при любой причине.
 */
function issueCodeFor(phone: string, send: Sender): Promise<IssueOutcome> {
  const admin = adminPhones().has(phone);
  const opts: IssueOpts = { resendSec: TG_BOT_RESEND_SEC, link: lkLinkBase() !== null, html: true };
  return admin
    ? issueAdminCode(phone, send, BOT_IP, codeText(true), linkMarkup(true), process.env, opts)
    : issueTgCode(phone, send, BOT_IP, codeText(false), linkMarkup(false), opts);
}

/** Код не ушёл — одно и то же при любой причине (нет сотрудника с доступом, вход закрыт, нет ключа, код только что слали): по тексту не видно, есть ли такой сотрудник. */
const noCodeText = (): string => `Код придёт сюда, когда вы нажмёте ${SITE_BUTTON} на сайте. Если код уже приходил — он выше в этом чате.`;

/** Выпустить код чату по его номерам, самый свежий первым: первый номер, по которому код ушёл, — конец (человек с двумя номерами в одном чате получает код по тому, где есть доступ).
 *  Каждый проверенный номер подтверждаем за этим чатом (`bindTgContact`): код, запрошенный на сайте, пойдёт в тот чат, где человек сейчас. → true, если код ушёл. */
async function codeToChat(phones: string[], chatId: number, send: Sender): Promise<boolean> {
  for (const phone of phones) {
    await bindTgContact(phone, chatId);
    if ((await issueCodeFor(phone, send)) === "issued") return true;
  }
  return false;
}

/**
 * Разобрать сообщение боту.
 * • Свой контакт (`user_id` совпал) → запомнить номер, «Номер подключён.» (кнопка «Поделиться» убирается) и СРАЗУ код тем же путём, что кнопка на сайте (`issueTgCode`: живых кодов не больше трёх);
 *   нет сотрудника с доступом — нейтральное «код придёт, когда нажмёте кнопку на сайте» без слов «такого номера нет». Чужой контакт — отказ, ничего не запоминаем.
 * • Любое другое сообщение из уже подключённого чата (в том числе /start с параметром глубокой ссылки) → номер НЕ просим: сразу код и кнопка-ссылка.
 * • Из неизвестного чата → один раз просим поделиться номером.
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
    await send(chat.id, "Номер подключён.", HIDE);
    if (!(await codeToChat([phone], chat.id, send))) await send(chat.id, noCodeText());
    return;
  }
  const phones = await tgPhonesOfChat(chat.id);
  if (phones.length === 0) {
    await send(chat.id, "Чтобы получить код входа, нажмите «Поделиться номером» внизу экрана — номер тот же, что вы дали нам при подключении.", SHARE);
    return;
  }
  if (!(await codeToChat(phones, chat.id, send))) await send(chat.id, noCodeText());
}
