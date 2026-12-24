// Ссылки входа в кабинет партнёра: выдать → (письмо) → открыть → погасить. Ссылка — 32 случайных байта, в базе только хеш;
// живёт 15 минут, срабатывает один раз (погашение одним `update … returning`: два одновременных нажатия — войдёт один).
// Живая ссылка у сотрудника одна: новый запрос гасит прежние. Не человек, не тот, остановленный — выглядит для запросившего одинаково (см. `requestLoginLink`).

import { createHash, randomBytes } from "node:crypto";
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { LOGIN_LINK_MINUTES, sendLoginLinkMail, type Mailer } from "@/lib/mail/lk-login";
import { rows } from "@/lib/trial/sql";

export const EMAIL_RE = /^[^\s@]{1,64}@[^\s@]{1,190}\.[^\s@]{2,}$/;
const TOKEN_RE = /^[A-Za-z0-9_-]{43}$/;

export const normalizeEmail = (raw: string): string => raw.trim().toLowerCase();
export const tokenHash = (token: string): string => createHash("sha256").update(token).digest("hex");
export const isToken = (v: unknown): v is string => typeof v === "string" && TOKEN_RE.test(v);

/** Сотрудник по почте: строка `partner_staff`; нет её, но это почта партнёра, внесённая владельцем в «Партнёры», — заводим администратора. */
async function staffByEmail(email: string): Promise<{ id: number } | null> {
  const [s] = await rows<{ id: string }>(sql`
    select s.id from partner_staff s join partners p on p.id = s.partner_id
    where s.email = ${email} and s.active and not p.stopped limit 1`);
  if (s) return { id: Number(s.id) };
  const [taken] = await rows<{ id: string }>(sql`select id from partner_staff where email = ${email} limit 1`);
  if (taken) return null;   // строка есть, но выключена или партнёр остановлен — не входит
  const [p] = await rows<{ id: string }>(sql`select id from partners where lower(email) = ${email} and not stopped order by created_at limit 1`);
  if (!p) return null;
  const [made] = await rows<{ id: string }>(sql`
    insert into partner_staff (partner_id, email, role) values (${p.id}, ${email}, 'admin')
    on conflict (email) do nothing returning id`);
  return made ? { id: Number(made.id) } : staffByEmail(email);
}

export type LinkRequest = { known: boolean; send?: Promise<boolean> };

/**
 * Запрос ссылки. Известная почта — ссылка выдана, письмо уходит (в `send`, ручка его не ждёт: ответ не выдаёт, есть ли такая почта);
 * неизвестная — ничего не делаем. Ручка отвечает одинаково в обоих случаях.
 */
export async function requestLoginLink(emailRaw: string, origin: string, mailer?: Mailer, now = Date.now()): Promise<LinkRequest> {
  const email = normalizeEmail(emailRaw);
  if (!EMAIL_RE.test(email)) return { known: false };
  const staff = await staffByEmail(email);
  if (!staff) return { known: false };
  const token = randomBytes(32).toString("base64url");
  const expires = new Date(now + LOGIN_LINK_MINUTES * 60_000);
  await db().transaction(async (tx) => {
    await tx.execute(sql`update lk_login_links set used_at = now() where staff_id = ${staff.id} and used_at is null`);
    await tx.execute(sql`insert into lk_login_links (token_hash, staff_id, expires_at) values (${tokenHash(token)}, ${staff.id}, ${expires.toISOString()})`);
  });
  const url = `${origin.replace(/\/$/, "")}/lk/vhod/ssylka?t=${token}`;
  return { known: true, send: sendLoginLinkMail(email, url, mailer).catch(() => false) };
}

/** Годна ли ссылка (не гасит): для страницы «Войти в кабинет». */
export async function peekLoginLink(token: string): Promise<boolean> {
  if (!isToken(token)) return false;
  const [r] = await rows<{ ok: boolean }>(sql`
    select true as ok from lk_login_links l
      join partner_staff s on s.id = l.staff_id join partners p on p.id = s.partner_id
    where l.token_hash = ${tokenHash(token)} and l.used_at is null and l.expires_at > now() and s.active and not p.stopped`);
  return !!r;
}

/** Погасить ссылку и вернуть сотрудника; null — ссылка не та, старая, уже использованная или сотрудник/партнёр остановлен. */
export async function consumeLoginLink(token: string): Promise<number | null> {
  if (!isToken(token)) return null;
  const [r] = await rows<{ staff_id: string }>(sql`
    update lk_login_links set used_at = now()
    where token_hash = ${tokenHash(token)} and used_at is null and expires_at > now() returning staff_id`);
  if (!r) return null;
  const [ok] = await rows<{ ok: boolean }>(sql`
    select true as ok from partner_staff s join partners p on p.id = s.partner_id where s.id = ${r.staff_id} and s.active and not p.stopped`);
  return ok ? Number(r.staff_id) : null;
}
