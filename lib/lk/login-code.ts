// Вход в кабинет партнёра по телефону (владелец, TG 5225/5226): код из Телеграм-бота (10 минут, один раз) или постоянный код из 6 цифр.
// В базе — только подпись кода (HMAC на ключе кодов `LK_CODE_KEY` — нет его, то на `TRIAL_OWN_KEY` как есть, — с номером сотрудника; `lib/secret-derive.ts`): утечка базы кода не открывает без ключа.
// Перебор (дыра 5 проверки API r11, Z130): неверные попытки считаются по ПАРЕ «кто + адрес клиента» и по способу (постоянный код / код из бота — счётчики раздельные):
// 5 подряд закрывают вход на 15 минут ЭТОМУ адресу для ЭТОГО способа, верный ввод счётчик пары обнуляет. Чужой адрес партнёра не закрывает: вход остаётся открытым с его адреса.
// Чтобы перебор с многих адресов тоже упирался, у настоящего сотрудника есть общий потолок: 50 неверных за сутки (со всех адресов) закрывают вход ему на час (запись `login.flood` в журнале).
// «Кто» — сотрудник (`s:<id>`) или, если такого телефона нет, хеш телефона (`p:…`): счёт и ответы одинаковые, по ним не видно, какой телефон настоящий.
// Запрос кода в бота отвечает «sent» всем (и без бота у человека, и без такого телефона); новый запрос не гасит прежние живые коды (до трёх) и чаще раза в минуту код не шлёт.

import { createHmac, randomInt } from "node:crypto";
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { normalizePhone } from "@/lib/lk/phone";
import { codeKey } from "@/lib/secret-derive";
import { safeEqual } from "@/lib/safe-equal";
import { rows } from "@/lib/trial/sql";

export const CODE_RE = /^\d{6}$/;
export const TG_CODE_MINUTES = 10;
export const MAX_FAILS = 5;
export const LOCK_MINUTES = 15;
/** Общий потолок неверных попыток на сотрудника за сутки (со всех адресов) и на сколько минут он закрывает вход. */
export const DAY_FAILS_MAX = 50;
export const DAY_LOCK_MINUTES = 60;
/** Код в бота: не чаще раза в `TG_RESEND_SEC` секунд на сотрудника; живых кодов одновременно не больше `TG_LIVE_CODES`. */
export const TG_RESEND_SEC = 60;
export const TG_LIVE_CODES = 3;

export type LoginKind = "perm" | "tg";

/** Хеш с ключом кодов (или без него, если ключа нет): телефоны и адреса в счётчиках открытым текстом не лежат. */
const tag = (label: string, v: string, env: NodeJS.ProcessEnv = process.env): string =>
  createHmac("sha256", codeKey(env) ?? "no-key").update(`${label}|${v}`).digest("hex").slice(0, 24);
const ipKey = (ip: string): string => tag("lk-ip", ip);
/** Кто считается: настоящий сотрудник — `s:<id>`; такого телефона нет — `p:<хеш телефона>` (счёт и ответы те же). */
const whoOf = (staff: { id: number } | null, phone: string): string => (staff ? `s:${staff.id}` : `p:${tag("lk-phone", phone)}`);

/** Подпись кода сотрудника; null — на сервере нет ключа (пропуска нет ни у кого). */
export function codeHash(staffId: number, code: string, env: NodeJS.ProcessEnv = process.env): string | null {
  const k = codeKey(env);
  return k ? createHmac("sha256", k).update(`lk-code|${staffId}|${code}`).digest("hex") : null;
}

const newCode = (): string => String(randomInt(0, 1_000_000)).padStart(6, "0");

/**
 * Сотрудник по телефону: строка `partner_staff`; нет её, но это телефон партнёра, внесённый владельцем в «Партнёры», — заводим администратора.
 * Выключенный сотрудник и остановленный партнёр — как «нет такого».
 */
export async function staffByPhone(phone: string): Promise<{ id: number; partnerId: string } | null> {
  const [s] = await rows<{ id: string; partner_id: string }>(sql`
    select s.id, s.partner_id from partner_staff s join partners p on p.id = s.partner_id
    where s.phone = ${phone} and s.active and not p.stopped limit 1`);
  if (s) return { id: Number(s.id), partnerId: s.partner_id };
  const [taken] = await rows<{ id: string }>(sql`select id from partner_staff where phone = ${phone} limit 1`);
  if (taken) return null;   // строка есть, но выключена или партнёр остановлен — не входит
  const [p] = await rows<{ id: string }>(sql`select id from partners where phone = ${phone} and not stopped order by created_at limit 1`);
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

/** Учесть неверную попытку пары «кто + адрес + способ». Возвращает true, если эта попытка закрыла вход этой паре. */
async function recordFail(who: string, ipk: string, kind: LoginKind): Promise<boolean> {
  const [r] = await rows<{ locked: boolean }>(sql`
    insert into lk_login_fails (who, ip_hash, kind, fails) values (${who}, ${ipk}, ${kind}, 1)
    on conflict (who, ip_hash, kind) do update set
      fails = case when lk_login_fails.locked_until is not null and lk_login_fails.locked_until <= now() then 1 else lk_login_fails.fails + 1 end,
      locked_until = case when (case when lk_login_fails.locked_until is not null and lk_login_fails.locked_until <= now() then 1 else lk_login_fails.fails + 1 end) >= ${MAX_FAILS}
                          then now() + make_interval(mins => ${LOCK_MINUTES}) else null end,
      updated_at = now()
    returning (locked_until is not null) as locked`);
  if (Math.random() < 0.02) await rows(sql`delete from lk_login_fails where updated_at < now() - interval '2 days'`);   // старые счётчики не копятся
  return !!r?.locked;
}

/** Общий потолок настоящего сотрудника: неверных за сутки со всех адресов. Дошёл до `DAY_FAILS_MAX` — вход закрыт всем на час, счёт с нуля, запись в журнал. */
async function recordDay(staffId: number): Promise<boolean> {
  const who = "s:" + staffId;
  const [r] = await rows<{ n: number }>(sql`
    insert into lk_login_fails (who, ip_hash, kind, fails) values (${who}, '*', 'day', 1)
    on conflict (who, ip_hash, kind) do update set
      fails = case when lk_login_fails.window_start <= now() - interval '1 day' then 1 else lk_login_fails.fails + 1 end,
      window_start = case when lk_login_fails.window_start <= now() - interval '1 day' then now() else lk_login_fails.window_start end,
      updated_at = now()
    returning fails as n`);
  if ((r?.n ?? 0) < DAY_FAILS_MAX) return false;
  await rows(sql`update lk_login_fails set fails = 0, window_start = now(), locked_until = now() + make_interval(mins => ${DAY_LOCK_MINUTES})
    where who = ${who} and ip_hash = '*' and kind = 'day'`);
  await rows(sql`insert into admin_audit_log (action, partner_id, detail)
    select 'login.flood', partner_id, ${JSON.stringify({ staff: staffId, fails: DAY_FAILS_MAX, lockMinutes: DAY_LOCK_MINUTES })}::jsonb from partner_staff where id = ${staffId}`);
  return true;
}

const clearPair = (who: string, ipk: string, kind: LoginKind) => rows(sql`delete from lk_login_fails where who = ${who} and ip_hash = ${ipk} and kind = ${kind}`);

/** Вход закрыт этой паре (или сотруднику целиком — суточный потолок). */
async function isLocked(who: string, ipk: string, kind: LoginKind): Promise<boolean> {
  const [r] = await rows<{ locked: boolean }>(sql`
    select exists (select 1 from lk_login_fails where locked_until > now() and who = ${who}
      and ((ip_hash = ${ipk} and kind = ${kind}) or (ip_hash = '*' and kind = 'day'))) as locked`);
  return !!r?.locked;
}

/** Проверка кода: `kind` — постоянный (`perm`) или из бота (`tg`); `ip` — адрес клиента (счёт ошибок по паре с ним). Верный код из бота гасится сразу. */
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
  if (!staff || !h) {
    ok = false;   // такого телефона нет: счёт и ответ те же, что у неверного кода
  } else if (kind === "perm") {
    const [r] = await rows<{ code_hash: string | null }>(sql`select code_hash from partner_staff where id = ${staff.id}`);
    ok = !!r?.code_hash && safeEqual(r.code_hash, h);
  } else {
    const [r] = await rows<{ id: string }>(sql`
      update lk_login_codes set used_at = now()
      where id = (select id from lk_login_codes where staff_id = ${staff.id} and used_at is null and expires_at > now() and code_hash = ${h} order by id desc limit 1)
        and used_at is null returning id`);
    ok = !!r;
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
  const phone = normalizePhone(phoneRaw);
  if (!phone) return "sent";
  const staff = await staffByPhone(phone);
  if (!staff || (await isLocked("s:" + staff.id, ipKey(ip), "tg"))) return "sent";
  const chat = await tgChatOf(phone);
  if (chat === null) return "sent";
  const [recent] = await rows<{ n: number }>(sql`
    select count(*)::int as n from lk_login_codes where staff_id = ${staff.id} and created_at > now() - make_interval(secs => ${TG_RESEND_SEC})`);
  if ((recent?.n ?? 0) > 0) return "sent";
  const code = newCode();
  const h = codeHash(staff.id, code);
  if (!h) return "sent";
  const expires = new Date(Date.now() + TG_CODE_MINUTES * 60_000).toISOString();
  await db().transaction(async (tx) => {
    await tx.execute(sql`update lk_login_codes set used_at = now() where staff_id = ${staff.id} and used_at is null
      and id not in (select id from lk_login_codes where staff_id = ${staff.id} and used_at is null order by id desc limit ${TG_LIVE_CODES - 1})`);
    await tx.execute(sql`insert into lk_login_codes (staff_id, code_hash, expires_at) values (${staff.id}, ${h}, ${expires})`);
  });
  await send(chat, `Код для входа в кабинет RemLab: ${code}\nДействует ${TG_CODE_MINUTES} минут. Никому его не сообщайте.`).catch(() => false);
  return "sent";
}
