// Вход в кабинет партнёра по телефону (владелец, TG 5225/5226): код из Телеграм-бота (10 минут, один раз) или постоянный код из 6 цифр.
// В базе — только подпись кода (HMAC на ключе кодов `LK_CODE_KEY` — нет его, то на `TRIAL_OWN_KEY` как есть, — с номером сотрудника; `lib/secret-derive.ts`): утечка базы кода не открывает без ключа.
// Перебор (дыра 5 проверки API r11, Z130): неверные попытки считаются по ПАРЕ «кто + адрес клиента» и по способу (постоянный код / код из бота — счётчики раздельные):
// 5 подряд закрывают вход на 15 минут ЭТОМУ адресу для ЭТОГО способа, верный ввод счётчик пары обнуляет. Чужой адрес партнёра не закрывает: вход остаётся открытым с его адреса.
// Чтобы перебор с многих адресов тоже упирался, у настоящего сотрудника есть общий потолок: 50 неверных за сутки (со всех адресов) закрывают вход ему на час (запись `login.flood` в журнале).
// «Кто» — сотрудник (`s:<id>`) или, если такого телефона нет, хеш телефона (`p:…`): счёт и ответы одинаковые, по ним не видно, какой телефон настоящий.
// Запрос кода в бота отвечает «sent» всем (и без бота у человека, и без такого телефона); новый запрос не гасит прежние живые коды (до трёх) и чаще раза в минуту код не шлёт.

import { createHmac } from "node:crypto";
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

/** Подключён ли бот к телефону (человек нажал Start и поделился номером). */
export async function tgChatOf(phone: string): Promise<number | null> {
  const [r] = await rows<{ chat_id: string }>(sql`select chat_id from lk_tg_contacts where phone = ${phone}`);
  return r ? Number(r.chat_id) : null;
}

/** Номер, к которому привязан этот чат (бот уже знает человека: /start не просит номер снова); null — чат не подключён. Если номеров несколько — последний. */
export async function tgPhoneOfChat(chatId: number): Promise<string | null> {
  const [r] = await rows<{ phone: string }>(sql`select phone from lk_tg_contacts where chat_id = ${chatId} order by created_at desc limit 1`);
  return r?.phone ?? null;
}

/** Запомнить: этот номер — этот чат. Вызывает только бот, получивший собственный контакт человека. */
export async function bindTgContact(phone: string, chatId: number): Promise<void> {
  await rows(sql`insert into lk_tg_contacts (phone, chat_id) values (${phone}, ${chatId})
    on conflict (phone) do update set chat_id = excluded.chat_id, created_at = now()`);
}

export type Sender = (chatId: number, text: string, markup?: Record<string, unknown>) => Promise<boolean>;
/** `need_bot` сервер больше не отдаёт (выдавал настоящий телефон без бота); тип оставлен, чтобы прежний экран не сломался. */
export type CodeRequest = "sent" | "need_bot" | "no_bot";

/**
 * Запрос кода в Телеграм. «sent» — всегда, когда бот на сервере настроен: и код ушёл, и такого телефона нет, и бот у человека не открыт, и вход закрыт,
 * и код только что уже слали (по ответу не видно, кто подключён); «no_bot» — бота на сервере нет (нужен только постоянный код) — это про сервер, не про телефон.
 * Новый запрос не гасит прежние живые коды (держим до `TG_LIVE_CODES`) и чаще раза в `TG_RESEND_SEC` секунд на сотрудника код не шлёт.
 */
export async function requestTgCode(phoneRaw: unknown, send: Sender | null, ip: string = "local"): Promise<CodeRequest> {
  if (!send) return "no_bot";
  await issueTgCode(phoneRaw, send, ip, (code) => `Код для входа в кабинет RemLab: ${code}\nДействует ${TG_CODE_MINUTES} минут. Никому его не сообщайте.`);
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
  text: (code: string) => string,
  markup?: Record<string, unknown>,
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
  const expires = new Date(Date.now() + TG_CODE_MINUTES * 60_000).toISOString();
  const made = await db().transaction(async (tx) => {
    await tx.execute(sql`select pg_advisory_xact_lock(2026122901, (${staff.id})::int)`);
    const recent = await tx.execute(sql`
      select 1 from lk_login_codes where staff_id = ${staff.id} and created_at > now() - make_interval(secs => ${TG_RESEND_SEC}) limit 1`);
    if ((recent as unknown as unknown[]).length > 0) return false;
    await tx.execute(sql`update lk_login_codes set used_at = now() where staff_id = ${staff.id} and used_at is null
      and id not in (select id from lk_login_codes where staff_id = ${staff.id} and used_at is null order by id desc limit ${TG_LIVE_CODES - 1})`);
    await tx.execute(sql`insert into lk_login_codes (staff_id, code_hash, expires_at) values (${staff.id}, ${h}, ${expires})`);
    return true;
  });
  if (!made) return "recent";
  await send(chat, text(code), markup).catch(() => false);
  return "issued";
}
