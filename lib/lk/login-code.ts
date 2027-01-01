// Вход в кабинет партнёра по телефону (владелец, TG 5225/5226): код из Телеграм-бота (10 минут, один раз) или постоянный код из 6 цифр.
// В базе — только подпись кода (HMAC на ключе кодов `LK_CODE_KEY` — нет его, то на `TRIAL_OWN_KEY` как есть, — с номером сотрудника; `lib/secret-derive.ts`): утечка базы кода не открывает без ключа.
// Перебор (дыра 5 проверки API r11, Z130): неверные попытки считаются по ПАРЕ «кто + адрес клиента» и по способу (постоянный код / код из бота — счётчики раздельные):
// 5 подряд закрывают вход на 15 минут ЭТОМУ адресу для ЭТОГО способа, верный ввод счётчик пары обнуляет. Чужой адрес партнёра не закрывает: вход остаётся открытым с его адреса.
// Чтобы перебор с многих адресов тоже упирался, у настоящего сотрудника есть общий потолок: 50 неверных за сутки (со всех адресов) закрывают вход ему на час (запись `login.flood` в журнале).
// «Кто» — сотрудник (`s:<id>`) или, если такого телефона нет, хеш телефона (`p:…`): счёт и ответы одинаковые, по ним не видно, какой телефон настоящий.
// Запрос кода в бота отвечает «sent» всем (и без бота у человека, и без такого телефона); новый запрос не гасит прежние живые коды (до трёх) и чаще раза в минуту код не шлёт.

import { createHmac, randomBytes } from "node:crypto";
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { normalizePhone } from "@/lib/lk/phone";
import { codeKey } from "@/lib/secret-derive";
import { DAY_FAILS_MAX, DAY_LOCK_MINUTES, LOCK_MINUTES, MAX_FAILS, clearPair, ipKey, isLocked, newCode, recordDay as recordDayFor, recordFail, tag, type LoginKind } from "@/lib/login/engine";
import { safeEqual } from "@/lib/safe-equal";
import { rows } from "@/lib/trial/sql";

export const CODE_RE = /^\d{6}$/;
export const TG_CODE_MINUTES = 10;
/** Код в бота: не чаще раза в `TG_RESEND_SEC` секунд на сотрудника; живых кодов одновременно не больше `TG_LIVE_CODES`. */
export const TG_RESEND_SEC = 60;
export const TG_LIVE_CODES = 3;
/**
 * Кнопка сайта «Получить код в Телеграме» (`requestTgCode`): не чаще раза в 192 с (3:12) — как в sup2; бот (человек сам нажал /start) держит свой промежуток (`TG_BOT_RESEND_SEC`),
 * а `TG_RESEND_SEC` (60 с) остаётся прежним: его берут «Админ» (`lib/admin/login.ts`) и код по умолчанию — вход в «Админ» не меняется (слово директора 01.01, Z3423).
 */
export const LK_RESEND_SEC = 192;
/** Запросы кода с сайта на один вход: не больше `LK_CODE_REQ_MAX` за `LK_CODE_REQ_WINDOW_SEC` секунд; дальше — исход `rate_limit` (сервер отвечает 429). */
export const LK_CODE_REQ_MAX = 3;
export const LK_CODE_REQ_WINDOW_SEC = 600;

export { DAY_FAILS_MAX, DAY_LOCK_MINUTES, LOCK_MINUTES, MAX_FAILS, type LoginKind };

/** Кто считается: настоящий сотрудник — `s:<id>`; такого телефона нет — `p:<хеш телефона>` (счёт и ответы те же). */
const whoOf = (staff: { id: number } | null, phone: string): string => (staff ? `s:${staff.id}` : `p:${tag("lk-phone", phone)}`);

/** Подпись кода сотрудника; null — на сервере нет ключа (пропуска нет ни у кого). */
export function codeHash(staffId: number, code: string, env: NodeJS.ProcessEnv = process.env): string | null {
  const k = codeKey(env);
  return k ? createHmac("sha256", k).update(`lk-code|${staffId}|${code}`).digest("hex") : null;
}

/**
 * Сотрудник по телефону: строка `partner_staff`; нет её, но это телефон партнёра, внесённый владельцем в «Партнёры», — заводим администратора.
 * Выключенный сотрудник — как «нет такого». Остановленный партнёр входит (только чтение готового, `lib/lk/auth.ts`).
 */
export async function staffByPhone(phone: string): Promise<{ id: number; partnerId: string } | null> {
  const [s] = await rows<{ id: string; partner_id: string }>(sql`
    select s.id, s.partner_id from partner_staff s join partners p on p.id = s.partner_id
    where s.phone = ${phone} and s.active limit 1`);   // остановленный партнёр входит: в кабинете ему открыто только чтение готового (Z134)
  if (s) return { id: Number(s.id), partnerId: s.partner_id };
  const [taken] = await rows<{ id: string }>(sql`select id from partner_staff where phone = ${phone} limit 1`);
  if (taken) return null;   // строка есть, но сотрудник выключен — не входит
  const [p] = await rows<{ id: string }>(sql`select id from partners where phone = ${phone} order by created_at limit 1`);
  if (!p) return null;
  const [made] = await rows<{ id: string }>(sql`
    insert into partner_staff (partner_id, phone, role) values (${p.id}, ${phone}, 'admin')
    on conflict (phone) where phone is not null do nothing returning id`);
  return made ? { id: Number(made.id), partnerId: p.id } : staffByPhone(phone);
}

/** Выдать постоянный код сотруднику (старый перестаёт работать, все счётчики ошибок и закрытия сотрудника снимаются). Вернуть код — его видит только тот, кто выдаёт. */
export async function issuePermanentCode(staffId: number): Promise<string | null> {
  const code = newCode();
  const h = codeHash(staffId, code);
  if (!h) return null;
  await rows(sql`update partner_staff set code_hash = ${h}, code_set_at = now(), login_fails = 0, locked_until = null where id = ${staffId}`);
  await rows(sql`delete from lk_login_fails where who = ${"s:" + staffId}`);
  return code;
}

export type CheckResult = { ok: true; staffId: number } | { ok: false; reason: "bad" | "locked" };

/** Общий потолок сотрудника за сутки (ядро — `lib/login/engine.ts`); закрыли — запись в журнал «Админ» по партнёру. */
const recordDay = (staffId: number): Promise<boolean> =>
  recordDayFor("s:" + staffId, async () => {
    await rows(sql`insert into admin_audit_log (action, partner_id, detail, actor)
    select 'login.flood', partner_id, ${JSON.stringify({ staff: staffId, fails: DAY_FAILS_MAX, lockMinutes: DAY_LOCK_MINUTES })}::jsonb, ${`кабинет: сотрудник ${staffId}`} from partner_staff where id = ${staffId}`);
  });

/** Подходит ли код сотрудника по ОДНОМУ виду: постоянный (`perm`, не гасится) или из бота (`tg`, подходящий гасится сразу). Ошибку не пишет. */
async function codeMatches(staffId: number, h: string, kind: LoginKind): Promise<boolean> {
  if (kind === "perm") {
    const [r] = await rows<{ code_hash: string | null }>(sql`select code_hash from partner_staff where id = ${staffId}`);
    return !!r?.code_hash && safeEqual(r.code_hash, h);
  }
  const [r] = await rows<{ id: string }>(sql`
    update lk_login_codes set used_at = now()
    where id = (select id from lk_login_codes where staff_id = ${staffId} and used_at is null and expires_at > now() and code_hash = ${h} order by id desc limit 1)
      and used_at is null returning id`);
  return !!r;
}

/**
 * Проверка кода: поле принимает ЛЮБОЙ годный код — из бота или постоянный. `kind` — вид, заявленный формой: по нему идут закрытие и счёт ошибок
 * (одна запись на попытку; пара «человек + адрес» не удваивается), другой вид проверяется без записи. `ip` — адрес клиента. Верный код из бота гасится сразу.
 */
export async function verifyCode(phoneRaw: unknown, codeRaw: unknown, kind: LoginKind, ip: string = "local"): Promise<CheckResult> {
  const phone = normalizePhone(phoneRaw);
  const code = typeof codeRaw === "string" ? codeRaw.trim() : "";
  if (!phone || !CODE_RE.test(code)) return { ok: false, reason: "bad" };
  const staff = await staffByPhone(phone);
  const who = whoOf(staff, phone);
  const ipk = ipKey(ip);
  if (await isLocked(who, ipk, kind)) return { ok: false, reason: "locked" };
  const h = staff ? codeHash(staff.id, code) : null;
  if (staff && !h) return { ok: false, reason: "bad" };
  let ok = false;
  if (staff && h) {
    // Одно поле кода (Z177-n53, владелец ввёл постоянный код в поле «из Телеграма»): сперва заявленный вид, потом другой — БЕЗ записи ошибки.
    // Ошибка пишется один раз, ниже, по заявленному виду; ответ не говорит, какой вид подошёл. Постоянный код не гасится, код из бота гасится.
    ok = (await codeMatches(staff.id, h, kind)) || (await codeMatches(staff.id, h, kind === "perm" ? "tg" : "perm"));
    // такого телефона нет — ok остаётся false: счёт и ответ те же, что у неверного кода
  }
  if (ok && staff) {
    await clearPair(who, ipk, kind);
    return { ok: true, staffId: staff.id };
  }
  const pairLocked = await recordFail(who, ipk, kind);
  const dayLocked = staff ? await recordDay(staff.id) : false;
  return { ok: false, reason: pairLocked || dayLocked ? "locked" : "bad" };
}

/** Чат, куда слать код этому телефону: самый свежий из подтверждённых (контакт или /start). У номера может быть несколько чатов (второй телефон человека, другой аккаунт) — они не стирают друг друга. null — бот не подключён. */
export async function tgChatOf(phone: string): Promise<number | null> {
  const [r] = await rows<{ chat_id: string }>(sql`select chat_id from lk_tg_contacts where phone = ${phone} order by created_at desc limit 1`);
  return r ? Number(r.chat_id) : null;
}

/** Номера, привязанные к этому чату, самый свежий первым (бот знает человека: /start не просит номер снова); пусто — чат не подключён (Z177-n76). */
export async function tgPhonesOfChat(chatId: number): Promise<string[]> {
  const r = await rows<{ phone: string }>(sql`select phone from lk_tg_contacts where chat_id = ${chatId} order by created_at desc`);
  return r.map((x) => x.phone);
}

/** Запомнить (или подтвердить): этот номер — этот чат. Вызывает только бот, получивший собственный контакт человека, и /start уже подключённого чата (тогда `created_at` обновляется — код с сайта пойдёт в этот чат).
 *  Пара «номер + чат»: второй чат того же номера первый не стирает (раньше стирал — и первый снова просили поделиться номером; Z177-n76). */
export async function bindTgContact(phone: string, chatId: number): Promise<void> {
  await rows(sql`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chatId})
    on conflict (phone, chat_id) do update set created_at = now()`);
}

/** Сообщение боту: текст, клавиатура (`reply_markup`) и вид текста (`html` — `parse_mode=HTML`, код в `<code>` копируется по касанию). */
export type Sender = (chatId: number, text: string, markup?: Record<string, unknown>, opts?: { html?: boolean }) => Promise<boolean>;
/** Клавиатура сообщения; функция получает токен ссылки входа этого кода (null — ссылки нет: нет ключа кодов), чтобы собрать кнопку-ссылку, и сам код — для кнопки «Скопировать код» (Z3489). */
export type Markup = Record<string, unknown> | ((token: string | null, code: string) => Record<string, unknown> | undefined);
/** Вид сообщения с кодом: текст, клавиатура и настройки выпуска. Один у бота и у кнопки сайта ( в ): код копируется, кнопка-ссылка ведёт на одноразовый вход (Z177-n76). */
export type CodeFormat = { text: (code: string, token: string | null) => string; markup?: Markup; opts?: IssueOpts };
export type IssueOpts = {
  /** Свой промежуток между кодами, секунд (бот: человек сам нажал /start — ждать минуту незачем; кнопка сайта — `LK_RESEND_SEC`; без значения — `TG_RESEND_SEC`). */
  resendSec?: number;
  /** Выпустить вместе с кодом одноразовую ссылку входа (токен отдаётся в `text` и `markup`). */
  link?: boolean;
  /** Текст — HTML. */
  html?: boolean;
};

/** Ссылка входа из бота: случайные 192 бита (не код!), в базе — подпись (HMAC на ключе кодов), срок и погашение — общие с кодом той же строки. */
export const LINK_RE = /^[A-Za-z0-9_-]{32}$/;
export const newLinkToken = (): string => randomBytes(24).toString("base64url");
export function linkHash(token: string, env: NodeJS.ProcessEnv = process.env): string | null {
  const k = codeKey(env);
  return k ? createHmac("sha256", k).update(`lk-link|${token}`).digest("hex") : null;
}
/** Токен ссылки с человеческим вводом: пробелы по краям — не часть токена; не 32 знака base64url — не токен. */
export const cleanToken = (v: unknown): string | null => {
  const t = typeof v === "string" ? v.trim() : "";
  return LINK_RE.test(t) ? t : null;
};
/** `need_bot` сервер больше не отдаёт (выдавал настоящий телефон без бота); тип оставлен, чтобы прежний экран не сломался. */
export type CodeRequest = "sent" | "need_bot" | "no_bot" | "rate_limit";

/**
 * Считает запрос кода с сайта на один вход («кто» — `s:<id>` или `p:<хеш телефона>`, как в счётчиках неверных попыток): не больше `LK_CODE_REQ_MAX` за `LK_CODE_REQ_WINDOW_SEC` секунд.
 * Считаются ВСЕ запросы, в том числе отклонённые промежутком `LK_RESEND_SEC`, и у несуществующего телефона тоже — иначе по ответу было бы видно, есть ли такой сотрудник.
 * Отказанный запрос счётчик не растит (долбёжка не продлевает закрытие). Окно скользящее: по строке на секунду в `rate_limits` (ключ `lk-code:<кто>`), под замком на ключ.
 * → `ok: true` (запрос засчитан) или `ok: false` + через сколько секунд освободится место.
 */
export async function takeCodeRequest(who: string): Promise<{ ok: true } | { ok: false; retryAfterSec: number }> {
  const key = `lk-code:${who}`;
  return db().transaction(async (tx) => {
    await tx.execute(sql`select pg_advisory_xact_lock(2026122902, hashtext(${key}))`);
    await tx.execute(sql`delete from rate_limits where key = ${key} and window_start <= now() - make_interval(secs => ${LK_CODE_REQ_WINDOW_SEC})`);
    const [r] = (await tx.execute(sql`
      select coalesce(sum(count), 0)::int as n,
             ceil(extract(epoch from (min(window_start) + make_interval(secs => ${LK_CODE_REQ_WINDOW_SEC}) - now())))::int as left_sec
      from rate_limits where key = ${key}`)) as unknown as Array<{ n: number; left_sec: number | null }>;
    if ((r?.n ?? 0) >= LK_CODE_REQ_MAX) return { ok: false as const, retryAfterSec: Math.max(1, r?.left_sec ?? LK_CODE_REQ_WINDOW_SEC) };
    await tx.execute(sql`
      insert into rate_limits (key, window_start, count) values (${key}, date_trunc('second', now()), 1)
      on conflict (key, window_start) do update set count = rate_limits.count + 1`);
    return { ok: true as const };
  });
}

/**
 * Запрос кода в Телеграм с сайта. «sent» — всегда, когда бот на сервере настроен: и код ушёл, и такого телефона нет, и бот у человека не открыт, и вход закрыт,
 * и код только что уже слали (по ответу не видно, кто подключён); «no_bot» — бота на сервере нет (нужен только постоянный код) — это про сервер, не про телефон.
 * «rate_limit» — больше `LK_CODE_REQ_MAX` запросов за `LK_CODE_REQ_WINDOW_SEC` секунд на один вход (`takeCodeRequest`; один ответ и для настоящего, и для выдуманного телефона);
 * через сколько секунд освободится место — в `out.retryAfterSec`. Новый запрос не гасит прежние живые коды (держим до `TG_LIVE_CODES`) и чаще раза в `LK_RESEND_SEC` секунд на сотрудника код не шлёт.
 */
export async function requestTgCode(phoneRaw: unknown, send: Sender | null, ip: string = "local", fmt?: CodeFormat, out?: { retryAfterSec?: number }): Promise<CodeRequest> {
  if (!send) return "no_bot";
  const phone = normalizePhone(phoneRaw);
  if (phone) {
    const lim = await takeCodeRequest(whoOf(await staffByPhone(phone), phone));
    if (!lim.ok) {
      if (out) out.retryAfterSec = lim.retryAfterSec;
      return "rate_limit";
    }
  }
  await issueTgCode(phoneRaw, send, ip, fmt?.text ?? ((code) => `Код для входа в кабинет RemLab: ${code}\nДействует ${TG_CODE_MINUTES} минут. Никому его не сообщайте.`), fmt?.markup, { ...fmt?.opts, resendSec: fmt?.opts?.resendSec ?? LK_RESEND_SEC });
  return "sent";
}

/** Итог выпуска кода; снаружи (в ответе сайта) по нему ничего не видно — различает его только бот, который говорит с хозяином номера. */
export type IssueOutcome = "issued" | "no_staff" | "locked" | "no_chat" | "recent" | "no_key";

/**
 * Выпуск кода в бота — ОДИН путь и для кнопки на сайте (`requestTgCode`), и для бота (свой контакт, /start подключённого чата; Z177-n53).
 * Сотрудник по телефону (`staffByPhone`) → вход не закрыт → бот подключён → не чаще раза в `TG_RESEND_SEC` → не больше `TG_LIVE_CODES` живых → код уходит в чат.
 * Проверка «недавно» и вставка — под замком на сотрудника: два одновременных запроса (сайт и бот) не выпустят два кода.
 * `text(code)` — текст сообщения; `markup` — клавиатура бота (например, убрать кнопку «Поделиться номером»).
 */
export async function issueTgCode(
  phoneRaw: unknown,
  send: Sender,
  ip: string,
  text: (code: string, token: string | null) => string,
  markup?: Markup,
  opts: IssueOpts = {},
): Promise<IssueOutcome> {
  const phone = normalizePhone(phoneRaw);
  if (!phone) return "no_staff";
  const staff = await staffByPhone(phone);
  if (!staff) return "no_staff";
  if (await isLocked("s:" + staff.id, ipKey(ip), "tg")) return "locked";
  const chat = await tgChatOf(phone);
  if (chat === null) return "no_chat";
  const code = newCode();
  const h = codeHash(staff.id, code);
  if (!h) return "no_key";
  const token = opts.link ? newLinkToken() : null;
  const lh = token ? linkHash(token) : null;
  const expires = new Date(Date.now() + TG_CODE_MINUTES * 60_000).toISOString();
  const gap = opts.resendSec ?? TG_RESEND_SEC;
  const made = await db().transaction(async (tx) => {
    await tx.execute(sql`select pg_advisory_xact_lock(2026122901, (${staff.id})::int)`);
    const recent = await tx.execute(sql`
      select 1 from lk_login_codes where staff_id = ${staff.id} and created_at > now() - make_interval(secs => ${gap}) limit 1`);
    if ((recent as unknown as unknown[]).length > 0) return false;
    await tx.execute(sql`update lk_login_codes set used_at = now() where staff_id = ${staff.id} and used_at is null
      and id not in (select id from lk_login_codes where staff_id = ${staff.id} and used_at is null order by id desc limit ${TG_LIVE_CODES - 1})`);
    await tx.execute(sql`insert into lk_login_codes (staff_id, code_hash, link_hash, expires_at) values (${staff.id}, ${h}, ${lh}, ${expires})`);
    return true;
  });
  if (!made) return "recent";
  const t = lh ? token : null;   // нет ключа кодов — ссылки нет (подписать нечем)
  await send(chat, text(code, t), typeof markup === "function" ? markup(t, code) : markup, { html: opts.html }).catch(() => false);
  return "issued";
}

/** Ссылка входа сотрудника: токен → строка кода той же записи; верный токен гасит запись (и код тоже). Строку находим только у действующего сотрудника, срок не вышел, не использована. null — не подошла. */
export async function consumeStaffLink(token: string, ipk: string): Promise<number | null | "locked"> {
  const h = linkHash(token);
  if (!h) return null;
  const [r] = await rows<{ id: string; staff_id: string }>(sql`
    select c.id, c.staff_id from lk_login_codes c join partner_staff s on s.id = c.staff_id
    where c.link_hash = ${h} and c.used_at is null and c.expires_at > now() and s.active`);
  if (!r) return null;
  const who = "s:" + r.staff_id;
  if (await isLocked(who, ipk, "tg")) return "locked";
  const [u] = await rows<{ staff_id: string }>(sql`update lk_login_codes set used_at = now() where id = ${r.id} and used_at is null returning staff_id`);
  if (!u) return null;
  await clearPair(who, ipk, "tg");
  return Number(u.staff_id);
}
