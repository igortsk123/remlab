// Вход в кабинет партнёра по телефону (владелец, TG 5225/5226): код из Телеграм-бота (10 минут, один раз) или постоянный код из 6 цифр.
// В базе — только подпись кода (HMAC на серверном ключе `TRIAL_OWN_KEY` с номером сотрудника): утечка базы кода не открывает без ключа.
// Перебор: неверные попытки по сотруднику (оба способа — один счётчик) — 5 подряд закрывают вход на 15 минут, верный ввод счётчик обнуляет.
// Ответы наружу одинаковые для «нет такого телефона» и «неверный код»: по ним нельзя узнать, кто подключён (кроме «закрыто на 15 минут» у реального сотрудника).

import { createHmac, randomInt } from "node:crypto";
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { normalizePhone } from "@/lib/lk/phone";
import { safeEqual } from "@/lib/safe-equal";
import { rows } from "@/lib/trial/sql";

export const CODE_RE = /^\d{6}$/;
export const TG_CODE_MINUTES = 10;
export const MAX_FAILS = 5;
export const LOCK_MINUTES = 15;

const MIN_KEY = 32;
const key = (env: NodeJS.ProcessEnv = process.env): string | null => {
  const k = env.TRIAL_OWN_KEY ?? "";
  return k.length >= MIN_KEY ? k : null;
};

/** Подпись кода сотрудника; null — на сервере нет ключа (пропуска нет ни у кого). */
export function codeHash(staffId: number, code: string, env: NodeJS.ProcessEnv = process.env): string | null {
  const k = key(env);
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

/** Выдать постоянный код сотруднику (старый перестаёт работать, счётчик ошибок и закрытие снимаются). Вернуть код — его видит только тот, кто выдаёт. */
export async function issuePermanentCode(staffId: number): Promise<string | null> {
  const code = newCode();
  const h = codeHash(staffId, code);
  if (!h) return null;
  await rows(sql`update partner_staff set code_hash = ${h}, code_set_at = now(), login_fails = 0, locked_until = null where id = ${staffId}`);
  return code;
}

export type CheckResult = { ok: true; staffId: number } | { ok: false; reason: "bad" | "locked" };

/** Учесть неверную попытку. Возвращает true, если эта попытка закрыла вход. */
async function recordFail(staffId: number): Promise<boolean> {
  const [r] = await rows<{ locked: boolean }>(sql`
    update partner_staff set
      login_fails = case when locked_until is not null and locked_until <= now() then 1 else login_fails + 1 end,
      locked_until = case when (case when locked_until is not null and locked_until <= now() then 1 else login_fails + 1 end) >= ${MAX_FAILS}
                          then now() + make_interval(mins => ${LOCK_MINUTES}) else null end
    where id = ${staffId} returning (locked_until is not null) as locked`);
  return !!r?.locked;
}

const clearFails = (staffId: number) => rows(sql`update partner_staff set login_fails = 0, locked_until = null where id = ${staffId}`);

async function isLocked(staffId: number): Promise<boolean> {
  const [r] = await rows<{ locked: boolean }>(sql`select (locked_until is not null and locked_until > now()) as locked from partner_staff where id = ${staffId}`);
  return !!r?.locked;
}

/** Проверка кода: `kind` — постоянный (`perm`) или из бота (`tg`). Верный код из бота гасится сразу. */
export async function verifyCode(phoneRaw: unknown, codeRaw: unknown, kind: "perm" | "tg"): Promise<CheckResult> {
  const phone = normalizePhone(phoneRaw);
  const code = typeof codeRaw === "string" ? codeRaw.trim() : "";
  if (!phone || !CODE_RE.test(code)) return { ok: false, reason: "bad" };
  const staff = await staffByPhone(phone);
  if (!staff) return { ok: false, reason: "bad" };
  if (await isLocked(staff.id)) return { ok: false, reason: "locked" };
  const h = codeHash(staff.id, code);
  if (!h) return { ok: false, reason: "bad" };
  let ok = false;
  if (kind === "perm") {
    const [r] = await rows<{ code_hash: string | null }>(sql`select code_hash from partner_staff where id = ${staff.id}`);
    ok = !!r?.code_hash && safeEqual(r.code_hash, h);
  } else {
    const [r] = await rows<{ id: string }>(sql`
      update lk_login_codes set used_at = now()
      where id = (select id from lk_login_codes where staff_id = ${staff.id} and used_at is null and expires_at > now() and code_hash = ${h} order by id desc limit 1)
        and used_at is null returning id`);
    ok = !!r;
  }
  if (ok) {
    await clearFails(staff.id);
    return { ok: true, staffId: staff.id };
  }
  return { ok: false, reason: (await recordFail(staff.id)) ? "locked" : "bad" };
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
export type CodeRequest = "sent" | "need_bot" | "no_bot";

/**
 * Запрос кода в Телеграм. «sent» — и когда код действительно ушёл, и когда такого телефона нет или вход закрыт (по ответу не видно, кто подключён);
 * «need_bot» — телефон подключён к кабинету, но человек ещё не открыл бота; «no_bot» — бот на сервере не настроен (нужен только постоянный код).
 */
export async function requestTgCode(phoneRaw: unknown, send: Sender | null): Promise<CodeRequest> {
  if (!send) return "no_bot";
  const phone = normalizePhone(phoneRaw);
  if (!phone) return "sent";
  const staff = await staffByPhone(phone);
  if (!staff || (await isLocked(staff.id))) return "sent";
  const chat = await tgChatOf(phone);
  if (chat === null) return "need_bot";
  const code = newCode();
  const h = codeHash(staff.id, code);
  if (!h) return "sent";
  const expires = new Date(Date.now() + TG_CODE_MINUTES * 60_000).toISOString();
  await db().transaction(async (tx) => {
    await tx.execute(sql`update lk_login_codes set used_at = now() where staff_id = ${staff.id} and used_at is null`);
    await tx.execute(sql`insert into lk_login_codes (staff_id, code_hash, expires_at) values (${staff.id}, ${h}, ${expires})`);
  });
  const ok = await send(chat, `Код для входа в кабинет RemLab: ${code}\nДействует ${TG_CODE_MINUTES} минут. Никому его не сообщайте.`).catch(() => false);
  return ok ? "sent" : "need_bot";
}
