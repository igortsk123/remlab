// Отчёт партнёра в поддержку (Z177-q20, шаг Р2): запись в `partner_support_reports` (миграция 106) + уведомление ВСЕМ админам ботом кабинета.
// Запись обязательна, уведомление — нет: нет бота или он упал — `notified_at` пуст, админ видит строку в списке. Дубль (тот же `reportId` или тот же текст за 10 минут) —
// ответ `duplicate` С НОМЕРОМ уже записанного отчёта (`id`, `notified`), без второй записи и без второго уведомления (c5, приёмка q20: клиент ждёт `id` всегда). Хранение — 90 дней (`SUPPORT_REPORTS_DAYS`), удаляет суточная уборка (`purgeSupportReports`).
// Чистая вырезка секретов — `lib/lk/support-scrub.ts`; кто и какая компания — только из сессии, из тела не берутся.

import { createHash } from "node:crypto";
import { sql, type SQL } from "drizzle-orm";
import { adminPhones } from "@/lib/admin/login";
import { tgChatOf } from "@/lib/lk/login-code";
import { lkTgSender } from "@/lib/lk/tg-bot";
import { fitBody, type ReportBody, type ReportIn } from "@/lib/lk/support-scrub";
import { rows } from "@/lib/trial/sql";

export const SUPPORT_DAYS = 90;
export const SUPPORT_RATE_MIN = { limit: 1, windowSec: 60 };      // не чаще 1 в минуту на компанию
export const SUPPORT_RATE_DAY = { limit: 20, windowSec: 86_400 };  // потолок суток (залипшая кнопка)
export const SUPPORT_DUP_MIN = 10;

export type SaveOut =
  | { ok: true; duplicate: false; id: number; body: ReportBody }
  | { ok: true; duplicate: true; id: number; notified: boolean }
  | { ok: false; error: "too_big" };

/** Слепок для сравнения «тот же отчёт»: без времени и без версии сборки — только то, что человек видел. */
export const bodySha = (b: ReportBody): string => createHash("sha256").update(JSON.stringify({ c: b.call, s: b.status, q: b.request, r: b.response, g: b.stages, n: b.note })).digest("hex");

export type Dup = { id: number; notified: boolean };
type DupRow = { id: string; notified_at: string | null };
const dupOf = (r: DupRow): Dup => ({ id: Number(r.id), notified: r.notified_at !== null });

/** Уже записанный такой же отчёт: тот же `reportId` (повтор окна) или тот же текст за 10 минут. Зовётся ДО счёта лимита: повтор лимит не тратит и второго уведомления не шлёт. */
export async function findDuplicate(partnerId: string, r: ReportIn, build: string): Promise<Dup | null> {
  const byId = await rows<DupRow>(sql`select id, notified_at from partner_support_reports where partner_id = ${partnerId} and report_id = ${r.reportId} limit 1`);
  if (byId.length) return dupOf(byId[0]!);
  const fit = fitBody(r, build);
  if (!fit) return null;   // слишком большой — решит saveReport (413)
  const same = await rows<DupRow>(sql`select id, notified_at from partner_support_reports
    where partner_id = ${partnerId} and body_sha = ${bodySha(fit.body)} and created_at > now() - make_interval(mins => ${SUPPORT_DUP_MIN}) order by id desc limit 1`);
  return same.length ? dupOf(same[0]!) : null;
}

export async function saveReport(partnerId: string, staffId: number | null, r: ReportIn, build: string): Promise<SaveOut> {
  const fit = fitBody(r, build);
  if (!fit) return { ok: false, error: "too_big" };
  const sha = bodySha(fit.body);
  const same = await rows<DupRow>(sql`select id, notified_at from partner_support_reports
    where partner_id = ${partnerId} and body_sha = ${sha} and created_at > now() - make_interval(mins => ${SUPPORT_DUP_MIN}) order by id desc limit 1`);
  if (same.length) return { ok: true, duplicate: true, ...dupOf(same[0]!) };
  const ins = await rows<{ id: string }>(sql`insert into partner_support_reports (report_id, partner_id, staff_id, body, body_sha, size_bytes)
    values (${r.reportId}, ${partnerId}, ${staffId}, ${JSON.stringify(fit.body)}::jsonb, ${sha}, ${fit.size})
    on conflict (partner_id, report_id) do nothing returning id`);
  if (!ins.length) {   // гонка двух одинаковых reportId: победила другая вставка
    const won = await rows<DupRow>(sql`select id, notified_at from partner_support_reports where partner_id = ${partnerId} and report_id = ${r.reportId} limit 1`);
    return { ok: true, duplicate: true, ...(won.length ? dupOf(won[0]!) : { id: 0, notified: false }) };
  }
  return { ok: true, duplicate: false, id: Number(ins[0]!.id), body: fit.body };
}

/** Чаты ВСЕХ админов (телефоны из `ADMIN_PHONES`, чат — после Start у бота), без повторов. */
export async function adminChats(env: NodeJS.ProcessEnv = process.env): Promise<number[]> {
  const out = new Set<number>();
  for (const phone of adminPhones(env)) {
    const chat = await tgChatOf(phone);
    if (chat !== null) out.add(chat);
  }
  return [...out];
}

/** Короткий текст уведомления: компания, вызов, код, время, номер записи. Сам отчёт в чат не шлём (там нет места для проверки секретов и он длинный). */
export function notifyText(id: number, company: { id: string; name: string }, b: ReportBody, mskAt: string): string {
  return [`Отчёт из «Проверки подключения» №${id}`, `Компания: ${company.name} (${company.id})`, `${b.call.method} ${b.call.path} → ${b.status === 0 ? "нет ответа" : b.status}`, `Время: ${mskAt} (МСК)`].join("\n");
}

/** Время для людей: по Москве, «30.12.2026 16:05». */
export function mskTime(d: Date): string {
  const p = new Intl.DateTimeFormat("ru-RU", { timeZone: "Europe/Moscow", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(d);
  const g = (t: string) => p.find((x) => x.type === t)?.value ?? "";
  return `${g("day")}.${g("month")}.${g("year")} ${g("hour")}:${g("minute")}`;
}

/** Рассылка админам. Сбой любого чата или бота записи не откатывает; `notified_at` ставится, если дошло хотя бы одному. Возвращает, сколько чатов получили. */
export async function notifyAdmins(id: number, company: { id: string; name: string }, b: ReportBody, now = new Date()): Promise<number> {
  let sent = 0;
  try {
    const send = lkTgSender();
    if (!send) return 0;
    const text = notifyText(id, company, b, mskTime(now));
    for (const chat of await adminChats()) if (await send(chat, text).catch(() => false)) sent++;
    if (sent) await rows(sql`update partner_support_reports set notified_at = now() where id = ${id}`);
  } catch {
    // уведомление необязательно: запись уже есть
  }
  return sent;
}

type Tx = { execute: (q: SQL) => Promise<unknown> };
export const supportDays = (env: Record<string, string | undefined> = process.env): number => {
  const n = Number(env.SUPPORT_REPORTS_DAYS);
  return Number.isInteger(n) && n >= 1 ? n : SUPPORT_DAYS;
};

/** Суточная уборка (`modules/retention/run.ts`): отчёты старше срока (90 дней) удаляются. */
export async function purgeSupportReports(tx: Tx, now: Date, env: Record<string, string | undefined> = process.env): Promise<{ kind: string; days: number; deleted: number }[]> {
  const days = supportDays(env);
  const before = new Date(now.getTime() - days * 86_400_000);
  const r = (await tx.execute(sql`delete from partner_support_reports where created_at < ${before.toISOString()}::timestamptz returning id`)) as unknown as unknown[];
  return [{ kind: "partner_support_reports", days, deleted: r.length }];
}
