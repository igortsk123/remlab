// Вход в «Админ» по телефону (Z144, владелец TG 5762: «вход как в sup2, по номеру телефона, никаких ключей»): телефон → код из Телеграм-бота (10 минут, один раз)
// или постоянный код из 6 цифр. Правила счёта ошибок и закрытия входа — те же и в том же коде, что у кабинета партнёра (`lib/login/engine.ts`): 5 неверных подряд
// закрывают вход паре «человек + адрес» на 15 минут, 50 за сутки закрывают его человеку на час; чужой адрес администратора не закрывает.
// Кто может войти — телефоны из переменной службы `ADMIN_PHONES` (через запятую; в коде, логах и базе телефонов нет: счёт ведётся по хешу).
// Постоянные коды — переменная службы `ADMIN_CODES`: «телефон:код» через запятую (код — 6 цифр); нет пары для телефона — этим способом он не входит.
// Бот и привязка номера к чату — те же, что у кабинета (`lk_tg_contacts`): администратор один раз открывает бота и делится своим номером.
// Ответы не выдают, какой телефон настоящий: чужой телефон и неверный код отвечают и считаются одинаково (метки `q:` против `a:`).

import { createHmac } from "node:crypto";
import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { CODE_RE, TG_CODE_MINUTES, TG_LIVE_CODES, TG_RESEND_SEC, linkHash, newLinkToken, tgChatOf, type CodeFormat, type CodeRequest, type IssueOpts, type IssueOutcome, type Markup, type Sender } from "@/lib/lk/login-code";
import { maskPhone, normalizePhone } from "@/lib/lk/phone";
import { DAY_FAILS_MAX, DAY_LOCK_MINUTES, clearPair, ipKey, isLocked, newCode, recordDay, recordFail, tag, type LoginKind } from "@/lib/login/engine";
import { safeEqual } from "@/lib/safe-equal";
import { codeKey } from "@/lib/secret-derive";
import { rows } from "@/lib/trial/sql";
import { auditInsert } from "@/lib/admin/audit";

const LIST = /[,;\n]+/;   // телефон может быть с пробелами и скобками, поэтому делим только запятой, точкой с запятой и переводом строки

/** Телефоны администраторов из `ADMIN_PHONES` (нормализованные, без повторов); пусто — входить некому. */
export function adminPhones(env: NodeJS.ProcessEnv = process.env): Set<string> {
  const out = new Set<string>();
  for (const part of (env.ADMIN_PHONES ?? "").split(LIST)) {
    const p = normalizePhone(part);
    if (p) out.add(p);
  }
  return out;
}

/** Постоянные коды из `ADMIN_CODES` («телефон:код,телефон:код»): телефон → код из 6 цифр. Битые пары пропускаются. */
function permanentCodes(env: NodeJS.ProcessEnv): Map<string, string> {
  const out = new Map<string, string>();
  for (const part of (env.ADMIN_CODES ?? "").split(LIST)) {
    const i = part.lastIndexOf(":");
    if (i <= 0) continue;
    const phone = normalizePhone(part.slice(0, i));
    const code = part.slice(i + 1);
    if (phone && CODE_RE.test(code)) out.set(phone, code);
  }
  return out;
}

/** Подпись кода (HMAC на ключе кодов, `lib/secret-derive.ts`): с видом (`perm`/`tg`) и телефоном; null — на сервере нет ключа (пропуска нет ни у кого). */
function sign(kind: LoginKind, phone: string, code: string, env: NodeJS.ProcessEnv): string | null {
  const k = codeKey(env);
  return k ? createHmac("sha256", k).update(`admin-${kind}|${phone}|${code}`).digest("hex") : null;
}

/** Кто считается: настоящий администратор — `a:<хеш>`; другого телефона нет — `q:<хеш>` (счёт и ответы те же). */
const whoOf = (isAdmin: boolean, phone: string): string => `${isAdmin ? "a" : "q"}:${tag("admin-phone", phone)}`;

export type AdminCheck = { ok: true; phone: string } | { ok: false; reason: "bad" | "locked" };

/** Запись в журнал «Админ»: кто вошёл (номер без середины) и как; сбой записи входу не мешает. */
async function audit(action: string, detail: Record<string, unknown>, actor: string): Promise<void> {
  try {
    await db().execute(auditInsert(action, null, detail, actor));
  } catch {
    /* журнал не должен ронять вход */
  }
}

/** Подходит ли код администратора по ОДНОМУ виду: постоянный (`perm`, не гасится) или из бота (`tg`, подходящий гасится сразу). Ошибку не пишет; ключа кодов нет — не подходит. */
async function adminCodeMatches(kind: LoginKind, phone: string, code: string, who: string, env: NodeJS.ProcessEnv): Promise<boolean> {
  const given = sign(kind, phone, code, env);
  if (!given) return false;
  if (kind === "perm") {
    const set = permanentCodes(env).get(phone);
    const want = set ? sign("perm", phone, set, env) : null;
    return !!want && safeEqual(want, given);
  }
  const [r] = await rows<{ id: string }>(sql`
    update admin_login_codes set used_at = now()
    where id = (select id from admin_login_codes where who = ${who} and used_at is null and expires_at > now() and code_hash = ${given} order by id desc limit 1)
      and used_at is null returning id`);
  return !!r;
}

/**
 * Проверка кода: поле принимает ЛЮБОЙ годный код — из бота или постоянный. `kind` — вид, заявленный формой: по нему идут закрытие и счёт ошибок
 * (одна запись на попытку), другой вид проверяется без записи. `ip` — адрес клиента. Верный код из бота гасится сразу, постоянный — нет.
 */
export async function verifyAdminCode(
  phoneRaw: unknown,
  codeRaw: unknown,
  kind: LoginKind,
  ip: string = "local",
  env: NodeJS.ProcessEnv = process.env,
): Promise<AdminCheck> {
  const phone = normalizePhone(phoneRaw);
  const code = typeof codeRaw === "string" ? codeRaw.trim() : "";
  if (!phone || !CODE_RE.test(code)) return { ok: false, reason: "bad" };
  const isAdmin = adminPhones(env).has(phone);
  const who = whoOf(isAdmin, phone);
  const ipk = ipKey(ip);
  if (await isLocked(who, ipk, kind)) return { ok: false, reason: "locked" };
  let matched: LoginKind | null = null;   // какой код подошёл на самом деле — только во внутренний журнал, ответ сайта этого не говорит
  if (isAdmin) {
    // Одно поле кода (Z177-n53): сперва заявленный вид, потом другой — без записи ошибки; ошибка пишется один раз, ниже, по заявленному виду.
    const other: LoginKind = kind === "perm" ? "tg" : "perm";
    matched = (await adminCodeMatches(kind, phone, code, who, env)) ? kind : (await adminCodeMatches(other, phone, code, who, env)) ? other : null;
  }
  if (matched) {
    await clearPair(who, ipk, kind);
    await audit("admin.login", { phone: maskPhone(phone), kind: matched, declared: kind }, maskPhone(phone));
    return { ok: true, phone };
  }
  const pairLocked = await recordFail(who, ipk, kind);
  // Суточный потолок — для любого телефона (иначе после 50 ошибок настоящий номер отвечает 429, чужой 401, и номер админа различим); в журнал — только для настоящего админа.
  const dayLocked = await recordDay(who, isAdmin ? () => audit("admin.login.flood", { phone: maskPhone(phone), fails: DAY_FAILS_MAX, lockMinutes: DAY_LOCK_MINUTES }, maskPhone(phone)) : async () => undefined);
  return { ok: false, reason: pairLocked || dayLocked ? "locked" : "bad" };
}

/** Итог выпуска кода администратору; тот же набор, что у кабинета (`IssueOutcome`). Снаружи, в ответе сайта, по нему ничего не видно. */
export type AdminIssueOutcome = IssueOutcome;

/**
 * Выпуск кода входа в «Админ» — ОДИН путь и для кнопки на сайте (`requestAdminCode`), и для бота (свой контакт, /start подключённого чата; Z177-n53).
 * Телефон в `ADMIN_PHONES` → вход не закрыт → бот подключён → не чаще раза в `TG_RESEND_SEC` → не больше `TG_LIVE_CODES` живых → код уходит в чат.
 * Проверка «недавно» и вставка — под замком на человека (сайт и бот в один миг не выпустят два кода). `text(code)` — текст; `markup` — клавиатура бота.
 */
export async function issueAdminCode(
  phoneRaw: unknown,
  send: Sender,
  ip: string,
  text: (code: string, token: string | null) => string,
  markup?: Markup,
  env: NodeJS.ProcessEnv = process.env,
  opts: IssueOpts = {},
): Promise<AdminIssueOutcome> {
  const phone = normalizePhone(phoneRaw);
  if (!phone || !adminPhones(env).has(phone)) return "no_staff";
  const who = whoOf(true, phone);
  if (await isLocked(who, ipKey(ip), "tg")) return "locked";
  const chat = await tgChatOf(phone);
  if (chat === null) return "no_chat";
  const code = newCode();
  const h = sign("tg", phone, code, env);
  if (!h) return "no_key";
  const token = opts.link ? newLinkToken() : null;
  const lh = token ? linkHash(token, env) : null;
  const expires = new Date(Date.now() + TG_CODE_MINUTES * 60_000).toISOString();
  const gap = opts.resendSec ?? TG_RESEND_SEC;
  const made = await db().transaction(async (tx) => {
    await tx.execute(sql`select pg_advisory_xact_lock(2026122902, hashtext(${who}))`);
    const recent = await tx.execute(sql`
      select 1 from admin_login_codes where who = ${who} and created_at > now() - make_interval(secs => ${gap}) limit 1`);
    if ((recent as unknown as unknown[]).length > 0) return false;
    await tx.execute(sql`update admin_login_codes set used_at = now() where who = ${who} and used_at is null
      and id not in (select id from admin_login_codes where who = ${who} and used_at is null order by id desc limit ${TG_LIVE_CODES - 1})`);
    await tx.execute(sql`insert into admin_login_codes (who, code_hash, link_hash, expires_at) values (${who}, ${h}, ${lh}, ${expires})`);
    return true;
  });
  if (!made) return "recent";
  const t = lh ? token : null;
  await send(chat, text(code, t), typeof markup === "function" ? markup(t, code) : markup, { html: opts.html }).catch(() => false);
  return "issued";
}

/** Ссылка входа администратора: токен → строка кода; телефон восстанавливается по `who` среди `ADMIN_PHONES` (в базе его нет); верный токен гасит строку (и код тоже),
 *  в журнал «Админ» — `admin.login` с `kind: "link"` (как при вводе кода). null — не подошла (нет строки, вышел срок, использована, номер убран из списка); "locked" — вход закрыт. */
export async function consumeAdminLink(token: string, ipk: string, env: NodeJS.ProcessEnv = process.env): Promise<string | null | "locked"> {
  const h = linkHash(token, env);
  if (!h) return null;
  const [r] = await rows<{ id: string; who: string }>(sql`
    select id, who from admin_login_codes where link_hash = ${h} and used_at is null and expires_at > now()`);
  if (!r) return null;
  const phone = [...adminPhones(env)].find((p) => whoOf(true, p) === r.who);
  if (!phone) return null;
  if (await isLocked(r.who, ipk, "tg")) return "locked";
  const [u] = await rows<{ id: string }>(sql`update admin_login_codes set used_at = now() where id = ${r.id} and used_at is null returning id`);
  if (!u) return null;
  await clearPair(r.who, ipk, "tg");
  await audit("admin.login", { phone: maskPhone(phone), kind: "link", declared: "link" }, maskPhone(phone));
  return phone;
}

/**
 * Запрос кода в Телеграм. «sent» — всегда, когда бот на сервере настроен (код ушёл, телефон не администратора, бот не открыт, вход закрыт, код только что слали —
 * по ответу не видно); «no_bot» — бота на сервере нет (остаётся постоянный код). Живых кодов до `TG_LIVE_CODES`, чаще раза в `TG_RESEND_SEC` секунд код не шлём.
 */
export async function requestAdminCode(
  phoneRaw: unknown,
  send: Sender | null,
  ip: string = "local",
  env: NodeJS.ProcessEnv = process.env,
  fmt?: CodeFormat,
): Promise<CodeRequest> {
  if (!send) return "no_bot";
  await issueAdminCode(phoneRaw, send, ip, fmt?.text ?? ((code) => `Код для входа в «Админ» RemLab: ${code}\nДействует ${TG_CODE_MINUTES} минут. Никому его не сообщайте.`), fmt?.markup, env, fmt?.opts);
  return "sent";
}
