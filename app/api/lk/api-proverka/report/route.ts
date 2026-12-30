// «Отправить отчёт в поддержку» из «Проверки API» (Z177-q20, шаг Р2, только тест-сайт — выключатель `LK_API_PROVERKA`, как у всей страницы): POST { reportId, method, path, status,
// requestBody?, responseText?, stages?, build?, ua?, note? } → запись в `partner_support_reports` + уведомление всем админам. Кто и какая компания — из сессии (`proverkaWho`:
// администратор компании или владелец с `?p=`); остановленной компании отправка РАЗРЕШЕНА (ей это нужнее всех). Сервер режет секреты сам (`lib/lk/support-scrub.ts`).
// Ответы: 200 { ok, id, notified } · 200 { ok, duplicate: true, id, notified } (повтор: второй записи и уведомления нет, id — прежней записи) · 400 bad_* · 413 too_big · 429 rate (не чаще 1 в минуту и 20 в сутки на компанию).

import { sql } from "drizzle-orm";
import { proverkaWho } from "@/lib/lk/api-proverka";
import { json } from "@/lib/lk/gate";
import { SUPPORT_RATE_DAY, SUPPORT_RATE_MIN, findDuplicate, notifyAdmins, saveReport } from "@/lib/lk/support-report";
import { parseReport } from "@/lib/lk/support-scrub";
import { checkLimits } from "@/lib/ratelimit";
import { rows } from "@/lib/trial/sql";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const RAW_MAX = 64 * 1024;   // всё тело запроса; больше — сразу 413, не разбираем

export async function POST(req: Request): Promise<Response> {
  const who = await proverkaWho(req);   // не write: остановленная компания проходит
  if (who instanceof Response) return who;
  const raw = await req.text().catch(() => "");
  if (raw.length > RAW_MAX) return json({ error: "too_big" }, 413);
  let parsed: unknown = null;
  try { parsed = JSON.parse(raw); } catch { /* пусто → bad_report_id */ }
  const p = parseReport(parsed);
  if (!p.ok) return json({ error: p.error }, 400);
  const build = process.env.APP_VERSION ?? "unknown";
  const dup = await findDuplicate(who.partnerId, p.r, build);   // и по reportId, и по тексту за 10 минут: повтор лимит не тратит
  if (dup) return json({ ok: true, duplicate: true, id: dup.id, notified: dup.notified });
  const rate = await checkLimits({ paid: false, rules: [
    { key: `lk-support:${who.partnerId}`, ...SUPPORT_RATE_MIN },
    { key: `lk-support-day:${who.partnerId}`, ...SUPPORT_RATE_DAY },
  ] });
  if (!rate.ok) return json({ error: "rate" }, 429, { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
  const [c] = await rows<{ id: string; name: string }>(sql`select id, name from partners where id = ${who.partnerId}`);
  if (!c) return json({ error: "bad_partner" }, 400);
  const saved = await saveReport(who.partnerId, who.by, p.r, build);
  if (!saved.ok) return json({ error: saved.error }, 413);
  if (saved.duplicate) return json({ ok: true, duplicate: true, id: saved.id, notified: saved.notified });
  const sent = await notifyAdmins(saved.id, c, saved.body);
  return json({ ok: true, id: saved.id, notified: sent > 0 });
}
