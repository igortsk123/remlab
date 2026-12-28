// «Админ → карточка загрузки» (кадры 6, 6б): всё про одну загрузку /try одним ответом — ссылки, откуда и когда загружено, подтверждение,
// путь задания, последние просмотры. Ключ правки агента сюда НЕ попадает: он отдаётся только по кнопке «Показать» (`revealAgent`), и каждый показ идёт в журнал.
// Журнал просмотров — таблица `admin_audit_log` (действия `uploads.*`): «кто» — колонка `actor` (маска телефона входа, Z130).

import { sql } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { CONFIRMED_SQL } from "@/lib/trial/buyer-gate";
import { accessLogDays, type Seen } from "@/lib/trial/access-log";
import { adminFlags, revealAgentLink, type Reveal } from "@/lib/trial/admin";
import { ACTIVATED_AT, iso } from "@/lib/admin/uploads";
import { accessFor } from "@/lib/admin/uploads-access";
import { auditInsert } from "@/lib/admin/audit";
import { TEST_REF_RE, browserLabel, shortId, type Activation, type UploadStatus } from "@/lib/admin/uploads-view";
import { AUTHOR_COLS, AUTHOR_JOIN, authorFields, type AuthorRaw } from "@/lib/admin/uploads";
import {
  JOURNAL_PER_PAGE, dbAction, viewAction,
  type AgentLink, type CardData, type JournalItem, type JournalQuery, type JournalResult, type Step, type ViewAction, type ViewRow,
} from "@/lib/admin/card-view";

/** Номер задания по форме (запрос всё равно с параметром): буквы, цифры, «-», «_», 6–40 знаков. */
export const validJobId = (id: string): boolean => /^[A-Za-z0-9_-]{6,40}$/.test(id);

const DAY = 86_400_000;

type Raw = {
  id: string; status: UploadStatus; partner_id: string | null; partner_name: string | null; partner_ref: string | null;
  created_at: string; started_at: string | null; komnaty_at: string | null; finished_at: string | null; expires_at: string | null;
  is_test: boolean; test_auto: boolean; days_left: number | null; no_key: boolean; saved: boolean; past_term: boolean; activation: Activation; activated_at: string | null;
} & AuthorRaw;

/** Запись в журнал просмотров. `dedupeSec` — не писать то же действие по той же загрузке чаще, чем раз в N секунд (обновление страницы). */
export async function logView(action: ViewAction, jobId: string | null, partnerId: string | null, seen: Seen, actor: string, o: { dedupeSec?: number; rows?: number } = {}): Promise<void> {
  const act = dbAction(action);
  if (o.dedupeSec && jobId) {
    const [d] = await rows<{ n: number }>(sql`select count(*)::int as n from admin_audit_log
      where action = ${act} and detail->>'job' = ${jobId} and at > now() - (${o.dedupeSec} * interval '1 second')`);
    if (d && d.n > 0) return;
  }
  const detail = { ...(jobId ? { job: jobId } : {}), ip: seen.ip, ...(seen.ua ? { ua: seen.ua.slice(0, 200) } : {}), ...(o.rows !== undefined ? { rows: o.rows } : {}) };
  await db().execute(auditInsert(act, partnerId, detail, actor));
}

async function viewsOf(id: string): Promise<ViewRow[]> {
  const r = await rows<{ at: string; action: string }>(sql`select ${iso(sql`at`)} as at, action from admin_audit_log
    where detail->>'job' = ${id} and action like 'uploads.%' order by at desc, id desc limit 20`);
  return r.flatMap((x) => {
    const a = viewAction(x.action);
    return a ? [{ at: x.at, action: a }] : [];
  });
}

function stepsOf(r: Raw): Step[] {
  const s: Step[] = [{ label: "Принято в очередь", at: r.created_at, tone: "ok" }];
  if (r.started_at) s.push({ label: "Прочитана планировка", at: r.started_at, tone: "ok" });
  if (r.komnaty_at) s.push({ label: "Собраны комнаты", at: r.komnaty_at, tone: "ok" });
  if (r.finished_at) {
    const end = r.status === "failed" ? { label: "Ошибка", tone: "bad" as const } : r.status === "cancelled" ? { label: "Отменено", tone: "gray" as const } : { label: "Тур готов", tone: "ok" as const };
    s.push({ ...end, at: r.finished_at });
  }
  return s;
}

/** Карточка одной загрузки; нет такого задания — null. Открытие карточки пишется в журнал просмотров. */
export async function getCard(id: string, origin: string, seen: Seen, actor: string): Promise<CardData | null> {
  if (!validJobId(id)) return null;
  const [r] = await rows<Raw>(sql`select j.id, (case when j.partner_revoked_at is not null then 'revoked' else j.status end) as status, j.partner_id, p.name as partner_name, j.partner_ref,
      ${iso(sql`j.created_at`)} as created_at, ${iso(sql`j.started_at`)} as started_at, ${iso(sql`j.komnaty_at`)} as komnaty_at,
      ${iso(sql`j.finished_at`)} as finished_at, ${iso(sql`j.result_expires_at`)} as expires_at,
      (coalesce(p.mode, '') = 'test' or j.is_test or coalesce(j.partner_ref, '') ~* ${TEST_REF_RE}) as is_test,
      (coalesce(p.mode, '') = 'test' or coalesce(j.partner_ref, '') ~* ${TEST_REF_RE}) as test_auto,
      floor(extract(epoch from (j.result_expires_at - now())) / 86400)::int as days_left,
      j.edit_key_hash is null as no_key, j.edit_key_enc is not null as saved, coalesce(j.result_expires_at < now(), false) as past_term,
      case when j.edit_key_hash is null then 'open' when ${CONFIRMED_SQL} then 'yes' else 'no' end as activation,
      ${iso(ACTIVATED_AT)} as activated_at, ${AUTHOR_COLS}
    from trial_jobs j left join partners p on p.id = j.partner_id ${AUTHOR_JOIN} where j.id = ${id}`);
  if (!r) return null;
  await logView("open", id, r.partner_id, seen, actor, { dedupeSec: 60 });
  const [acc, views, upAt] = await Promise.all([
    accessFor([id]),
    viewsOf(id),
    rows<{ at: string | null }>(sql`select ${iso(sql`min(at)`)} as at from trial_access_log where job_id = ${id} and event = 'upload'`),
  ]);
  const a = acc.get(id);
  const gone = r.status === "expired" || r.past_term;
  const agentLink: AgentLink = gone ? "gone" : r.no_key ? "open" : r.saved ? "saved" : "not_saved";
  const accessUntil = upAt[0]?.at ? new Date(new Date(upAt[0].at).getTime() + accessLogDays() * DAY).toISOString() : null;
  return {
    id: r.id,
    short: shortId(r.id),
    createdAt: r.created_at,
    partnerId: r.partner_id,
    partnerName: r.partner_name,
    partnerRef: r.partner_ref,
    ...authorFields(r),
    isTest: r.is_test,
    testAuto: r.test_auto,
    status: r.status,
    activation: r.activation,
    activatedAt: r.activated_at,
    buyerUrl: gone ? null : `${origin}/try/${r.id}`,
    agentLink,
    keysReadable: adminFlags().keysReadable,
    uploadIp: a?.uploadIp ?? null,
    browser: browserLabel(a?.uploadUa),
    confirmIp: a?.confirmIp ?? null,
    confirmBrowser: browserLabel(a?.confirmUa),
    confirmAt: a?.confirmAt ?? r.activated_at,
    expiresAt: r.expires_at,
    daysLeft: r.days_left,
    accessUntil,
    steps: stepsOf(r),
    views,
    origin,
  };
}

export type RevealOut = { ok: true; agentUrl: string } | { ok: false; status: number; error: string };

/** Ссылка агента по кнопке «Показать»: ключ расшифровывает модуль рабочего 1 (строка `key_view` в `trial_access_log`), у нас — запись в журнал просмотров. */
export async function revealAgent(id: string, origin: string, seen: Seen, actor: string): Promise<RevealOut> {
  const [j] = await rows<{ partner_id: string | null }>(sql`select partner_id from trial_jobs where id = ${id}`);
  if (!j) return { ok: false, status: 404, error: "not_found" };
  const r: Reveal = await revealAgentLink(id, seen);
  if (!r.ok) return { ok: false, status: r.status, error: r.error };
  await logView("key_show", id, j.partner_id, seen, actor);
  return { ok: true, agentUrl: origin + r.agentUrl };
}

/** Действие, о котором сообщил браузер (скопировал, открыл ссылку покупателя). Нет такого задания — false. */
/** Метка «тест» от админа: ставит или снимает признак у задания; кто и когда — в журнал действий. false — такого задания нет. */
export async function setTestMark(id: string, test: boolean, actor: string): Promise<boolean> {
  if (!validJobId(id)) return false;
  const r = await rows<{ id: string; partner_id: string | null }>(sql`update trial_jobs set is_test = ${test} where id = ${id} returning id, partner_id`);
  if (r.length === 0) return false;
  await db().execute(auditInsert("uploads.test_mark", r[0]!.partner_id, { job: shortId(id), test }, actor));
  return true;
}

export async function noteEvent(id: string, action: ViewAction, seen: Seen, actor: string): Promise<boolean> {
  const [j] = await rows<{ partner_id: string | null }>(sql`select partner_id from trial_jobs where id = ${id}`);
  if (!j) return false;
  await logView(action, id, j.partner_id, seen, actor);
  return true;
}

// ── Журнал просмотров (кадр 9) ───────────────────────────────────────────────────────────────────────────────────

export async function listJournal(q: JournalQuery): Promise<JournalResult> {
  const c = [sql`a.action like 'uploads.%'`];
  if (q.action !== "all") c.push(sql`a.action = ${dbAction(q.action)}`);
  if (q.q) c.push(sql`(starts_with(a.detail->>'job', ${q.q}) or position(lower(${q.q}) in lower(coalesce(p.name, ''))) > 0)`);
  const w = sql`where ${sql.join(c, sql` and `)}`;
  const from = sql`from admin_audit_log a left join partners p on p.id = a.partner_id ${w}`;
  const [{ n } = { n: 0 }] = await rows<{ n: number }>(sql`select count(*)::int as n ${from}`);
  const pages = Math.max(1, Math.ceil(n / JOURNAL_PER_PAGE));
  const page = Math.min(q.page, pages);
  const r = await rows<{ id: string; at: string; action: string; job: string | null; partner_name: string | null; cnt: string | null }>(
    sql`select a.id::text as id, ${iso(sql`a.at`)} as at, a.action, a.detail->>'job' as job, p.name as partner_name,
        case when a.action = 'uploads.export' then a.detail->>'rows' end as cnt
      ${from} order by a.at desc, a.id desc limit ${JOURNAL_PER_PAGE} offset ${(page - 1) * JOURNAL_PER_PAGE}`,
  );
  const items = r.flatMap((x): JournalItem[] => {
    const action = viewAction(x.action);
    return action
      ? [{ id: Number(x.id), at: x.at, action, jobId: x.job, short: x.job ? shortId(x.job) : null, partnerName: x.partner_name, count: x.cnt !== null && /^\d+$/.test(x.cnt) ? Number(x.cnt) : null }]
      : [];
  });
  return { items, total: n, page, pages };
}
