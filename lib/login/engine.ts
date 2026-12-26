// Общее ядро входа по телефону: счёт неверных попыток по паре «кто + адрес + способ», закрытие входа, суточный потолок, подпись и разовый код.
// Один источник для кабинета партнёра (`lib/lk/login-code.ts`) и для «Админ» (`lib/admin/login.ts`, Z144): правило «5 подряд — 15 минут, 50 за сутки — час» живёт здесь и нигде больше.
// Кто это (`who`) задаёт вызывающий: сотрудник ЛК `s:<id>` / `p:<хеш>`, администратор `a:<хеш>` / `q:<хеш>`; счётчики разных входов не пересекаются (другие метки), хотя таблица одна.

import { createHmac, randomInt } from "node:crypto";
import { sql } from "drizzle-orm";
import { codeKey } from "@/lib/secret-derive";
import { rows } from "@/lib/trial/sql";

export const MAX_FAILS = 5;
export const LOCK_MINUTES = 15;
/** Общий потолок неверных попыток на человека за сутки (со всех адресов) и на сколько минут он закрывает вход. */
export const DAY_FAILS_MAX = 50;
export const DAY_LOCK_MINUTES = 60;

export type LoginKind = "perm" | "tg";

/** Хеш с ключом кодов (или без него, если ключа нет): телефоны и адреса в счётчиках открытым текстом не лежат. */
export const tag = (label: string, v: string, env: NodeJS.ProcessEnv = process.env): string =>
  createHmac("sha256", codeKey(env) ?? "no-key").update(`${label}|${v}`).digest("hex").slice(0, 24);
export const ipKey = (ip: string): string => tag("lk-ip", ip);

export const newCode = (): string => String(randomInt(0, 1_000_000)).padStart(6, "0");

/** Учесть неверную попытку пары «кто + адрес + способ». Возвращает true, если эта попытка закрыла вход этой паре. */
export async function recordFail(who: string, ipk: string, kind: LoginKind): Promise<boolean> {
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

/** Общий потолок настоящего человека (сотрудник ЛК или администратор): неверных за сутки со всех адресов. Дошёл до `DAY_FAILS_MAX` — вход закрыт всем на час, счёт с нуля, запись в журнал. */
export async function recordDay(who: string, onFlood: () => Promise<void>): Promise<boolean> {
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
  await onFlood();
  return true;
}

export const clearPair = (who: string, ipk: string, kind: LoginKind) => rows(sql`delete from lk_login_fails where who = ${who} and ip_hash = ${ipk} and kind = ${kind}`);

/** Вход закрыт этой паре (или сотруднику целиком — суточный потолок). */
export async function isLocked(who: string, ipk: string, kind: LoginKind): Promise<boolean> {
  const [r] = await rows<{ locked: boolean }>(sql`
    select exists (select 1 from lk_login_fails where locked_until > now() and who = ${who}
      and ((ip_hash = ${ipk} and kind = ${kind}) or (ip_hash = '*' and kind = 'day'))) as locked`);
  return !!r?.locked;
}
