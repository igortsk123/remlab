// «Админ → Все загрузки» (кадр 5): задания /try и партнёров одним списком, счётчики, фильтры, поиск по номеру и IP, выгрузка в Excel.
// В ответ идёт только то, что нужно экрану: номер (6 знаков), дата, партнёр, статус, активация, IP и браузер. Ключи ссылок и текст объявления — нет:
// ссылка агента и карточка — следующий шаг (показ ключа пишется в журнал просмотров).

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { rows } from "@/lib/trial/sql";
import { CONFIRMED_SQL } from "@/lib/trial/buyer-gate";
import { accessFor, accessLogOn, jobsByIp } from "@/lib/admin/uploads-access";
import { auditInsert } from "@/lib/admin/audit";
import { buildXlsx } from "@/lib/admin/xlsx";
import { EXPORT_MAX, PER_PAGE, ACTIVATION_LABEL, FREE_PROBE, STATUS_LABEL, TEST_REF_RE, browserLabel, shortId, toParams, type Activation, type UploadStatus, type UploadsQuery } from "@/lib/admin/uploads-view";

export type UploadItem = {
  id: string;
  short: string;
  createdAt: string;
  partnerId: string | null;
  partnerName: string | null;
  /** «Тест»: наше задание, не человека (тестовый партнёр, номер объявления z…/test…/proba…, или метка админа). В списке с меткой, виден так же, как остальные. */
  isTest: boolean;
  status: UploadStatus;
  activation: Activation;
  activatedAt: string | null;
  uploadIp: string | null;
  browser: string | null;
  confirmIp: string | null;
  confirmBrowser: string | null;
};

export type UploadStats = { n30: number; today: number; activated30: number; busy: number; queued: number; failed30: number };

export type UploadsResult = {
  items: UploadItem[];
  total: number;
  page: number;
  pages: number;
  stats: UploadStats;
  partners: { id: string; name: string }[];
  /** Запись IP посетителей включена (TRIAL_ACCESS_LOG=1): иначе у новых загрузок в столбцах IP и браузер — прочерки. */
  access: boolean;
};

const TODAY = sql`(date_trunc('day', now() at time zone 'Europe/London') at time zone 'Europe/London')`;
const SINCE: Record<UploadsQuery["period"], SQL | null> = {
  today: TODAY,
  "7d": sql`(now() - interval '7 days')`,
  "30d": sql`(now() - interval '30 days')`,
  all: null,
};
export const iso = (c: SQL) => sql`to_char(${c} at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS"Z"')`;
export const ACTIVATED_AT = sql`(select min(r.created_at) from trial_rebuilds r where r.job_id = j.id and r.kind = 'edit' and r.progress @> '{"confirm": true}'::jsonb)`;

async function where(q: UploadsQuery): Promise<SQL> {
  const c: SQL[] = [];
  const since = SINCE[q.period];
  if (since) c.push(sql`j.created_at >= ${since}`);
  if (q.status !== "all") c.push(sql`j.status = ${q.status}`);
  if (q.partner === "none") c.push(sql`j.partner_id is null`);
  else if (q.partner !== "all") c.push(sql`j.partner_id = ${q.partner}`);
  if (q.act === "yes") c.push(sql`j.edit_key_hash is not null and ${CONFIRMED_SQL}`);
  if (q.act === "no") c.push(sql`j.edit_key_hash is not null and not ${CONFIRMED_SQL}`);
  if (q.q) {
    const ids = await jobsByIp(q.q);
    c.push(ids.length ? sql`(starts_with(j.id, ${q.q}) or j.id in (${sql.join(ids.map((i) => sql`${i}`), sql`, `)}))` : sql`starts_with(j.id, ${q.q})`);
  }
  return c.length ? sql`where ${sql.join(c, sql` and `)}` : sql``;
}

const SELECT = sql`select j.id, ${iso(sql`j.created_at`)} as created_at, j.partner_id, p.name as partner_name, (coalesce(p.mode, '') = 'test' or j.is_test or coalesce(j.partner_ref, '') ~* ${TEST_REF_RE}) as is_test, j.status,
    case when j.edit_key_hash is null then 'open' when ${CONFIRMED_SQL} then 'yes' else 'no' end as activation,
    ${iso(ACTIVATED_AT)} as activated_at
  from trial_jobs j left join partners p on p.id = j.partner_id`;

type Raw = { id: string; created_at: string; partner_id: string | null; partner_name: string | null; is_test: boolean; status: UploadStatus; activation: Activation; activated_at: string | null };

async function fetchRows(w: SQL, tail: SQL): Promise<UploadItem[]> {
  const r = await rows<Raw>(sql`${SELECT} ${w} order by j.created_at desc, j.id ${tail}`);
  const acc = await accessFor(r.map((x) => x.id));
  return r.map((x) => {
    const a = acc.get(x.id);
    return {
      id: x.id,
      short: shortId(x.id),
      createdAt: x.created_at,
      partnerId: x.partner_id,
      partnerName: x.partner_name,
      isTest: x.is_test,
      status: x.status,
      activation: x.activation,
      activatedAt: x.activated_at,
      uploadIp: a?.uploadIp ?? null,
      browser: browserLabel(a?.uploadUa),
      confirmIp: a?.confirmIp ?? null,
      confirmBrowser: browserLabel(a?.confirmUa),
    };
  });
}

async function stats(): Promise<UploadStats> {
  const [s] = await rows<UploadStats>(sql`select
      count(*) filter (where j.created_at >= now() - interval '30 days')::int as "n30",
      count(*) filter (where j.created_at >= ${TODAY})::int as "today",
      count(*) filter (where j.created_at >= now() - interval '30 days' and j.edit_key_hash is not null and ${CONFIRMED_SQL})::int as "activated30",
      count(*) filter (where j.status in ('queued', 'running'))::int as "busy",
      count(*) filter (where j.status = 'queued')::int as "queued",
      count(*) filter (where j.created_at >= now() - interval '30 days' and j.status = 'failed')::int as "failed30"
    from trial_jobs j`);
  return s ?? { n30: 0, today: 0, activated30: 0, busy: 0, queued: 0, failed30: 0 };
}

export async function listUploads(q: UploadsQuery): Promise<UploadsResult> {
  const w = await where(q);
  const [{ n } = { n: 0 }] = await rows<{ n: number }>(sql`select count(*)::int as n from trial_jobs j ${w}`);
  const pages = Math.max(1, Math.ceil(n / PER_PAGE));
  const page = Math.min(q.page, pages);
  const [items, st, partners] = await Promise.all([
    fetchRows(w, sql`limit ${PER_PAGE} offset ${(page - 1) * PER_PAGE}`),
    stats(),
    rows<{ id: string; name: string }>(sql`select id, name from partners order by lower(name), id`),
  ]);
  return { items, total: n, page, pages, stats: st, partners, access: accessLogOn() };
}

/** Выгрузка для Excel: те же фильтры, без страниц, не больше EXPORT_MAX строк; факт выгрузки (с фильтрами и числом строк) — в журнал. */
export async function exportUploads(q: UploadsQuery, actor: string): Promise<{ xlsx: Buffer; count: number }> {
  const w = await where(q);
  const items = await fetchRows(w, sql`limit ${EXPORT_MAX}`);
  const xlsx = buildXlsx({
    sheet: "Загрузки",
    head: ["Дата", "Партнёр", "Тест", "Номер", "Статус", "Ссылка покупателя", "Когда активирована", "IP загрузки", "Браузер загрузки", "IP подтверждения", "Браузер подтверждения"],
    rows: items.map((i) => [
      new Date(i.createdAt),
      i.partnerName ?? FREE_PROBE,
      i.isTest ? "тест" : "",
      i.short,
      STATUS_LABEL[i.status],
      ACTIVATION_LABEL[i.activation],
      i.activatedAt ? new Date(i.activatedAt) : null,
      i.uploadIp,
      i.browser,
      i.confirmIp,
      i.confirmBrowser,
    ]),
  });
  await db().execute(auditInsert("uploads.export", null, { filters: Object.fromEntries(toParams(q, false)), rows: items.length }, actor));
  return { xlsx, count: items.length };
}
