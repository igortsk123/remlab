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
import { EXPORT_MAX, PER_PAGE, ACTIVATION_LABEL, CHANNEL_LABEL, FREE_PROBE, STATUS_LABEL, TEST_REF_RE, authorOf, browserLabel, isChannel, shortId, toParams, type Activation, type JobChannel, type UploadStatus, type UploadsQuery } from "@/lib/admin/uploads-view";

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
  /** Z177: кто загрузил и каким путём; null — задание до миграции 095. `keyId` — номер ключа API (только у канала API). */
  author: string | null;
  channel: JobChannel | null;
  keyId: string | null;
  /** Z177-n47 ч.6: сохранён ли ключ правки агента (сам ключ — только по кнопке, POST …/link). false — кнопка «Скопировать ссылку агента» неактивна (иначе 409). */
  linkKey?: boolean;
  /** Z195-Э2 (TG 611): откуда ответ чтения (subscription | api | api_home_down | record | cache); null — задание до миграции 100 или воркер без поля. `readTag` — тег в списке: «запись» / «кэш», иначе null. */
  readSource: string | null;
  readTag: string | null;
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
  if (q.status === "revoked") c.push(sql`j.partner_revoked_at is not null`);
  else if (q.status !== "all") c.push(sql`j.status = ${q.status} and j.partner_revoked_at is null`);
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

/** Автор и канал задания (Z177, колонки 095): сотрудник — из `partner_staff`, остальное — из самого задания. Общий кусок для списка и карточки. */
export const AUTHOR_COLS = sql`j.source_channel as channel, j.api_key_id as key_id, j.created_by_staff_id as staff_id, nullif(trim(coalesce(s.name, '')), '') as staff_name, s.phone as staff_phone`;
export const AUTHOR_JOIN = sql`left join partner_staff s on s.id = j.created_by_staff_id`;
export type AuthorRaw = { channel: string | null; key_id: string | null; staff_id: string | null; staff_name: string | null; staff_phone: string | null };
export function authorFields(r: AuthorRaw): { author: string | null; channel: JobChannel | null; keyId: string | null } {
  const channel = isChannel(r.channel) ? r.channel : null;
  return { author: authorOf(channel, { id: r.staff_id === null ? null : Number(r.staff_id), name: r.staff_name, phone: r.staff_phone }), channel, keyId: channel === "api" ? r.key_id : null };
}

const SELECT = sql`select j.id, ${iso(sql`j.created_at`)} as created_at, j.partner_id, p.name as partner_name, (coalesce(p.mode, '') = 'test' or j.is_test or coalesce(j.partner_ref, '') ~* ${TEST_REF_RE}) as is_test,
    (case when j.partner_revoked_at is not null then 'revoked' else j.status end) as status,
    case when j.edit_key_hash is null then 'open' when ${CONFIRMED_SQL} then 'yes' else 'no' end as activation,
    ${iso(ACTIVATED_AT)} as activated_at, (j.edit_key_enc is not null) as link_key, j.read_source, ${AUTHOR_COLS}
  from trial_jobs j left join partners p on p.id = j.partner_id ${AUTHOR_JOIN}`;

type Raw = { id: string; created_at: string; partner_id: string | null; partner_name: string | null; is_test: boolean; status: UploadStatus; activation: Activation; activated_at: string | null; link_key?: boolean; read_source?: string | null } & AuthorRaw;

async function fetchRows(w: SQL, tail: SQL): Promise<UploadItem[]> {
  const r = await rows<Raw>(sql`${SELECT} ${w} order by j.created_at desc, j.id ${tail}`);
  const acc = await accessFor(r.map((x) => x.id));
  return r.map((x) => {
    const a = acc.get(x.id);
    return {
      id: x.id,
      short: shortId(x.id),
      createdAt: x.created_at,
      linkKey: x.link_key !== false,
      readSource: x.read_source ?? null,
      readTag: x.read_source === "record" ? "запись" : x.read_source === "cache" ? "кэш" : null,   // Z195-Э2 (TG 611): «Готово (из записи)» — настоящего чтения не было, пакет не списан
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
      ...authorFields(x),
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
    head: ["Дата", "Партнёр", "Автор", "Канал", "ID ключа", "Тест", "Номер", "Статус", "Ссылка покупателя", "Когда активирована", "IP загрузки", "Браузер загрузки", "IP подтверждения", "Браузер подтверждения"],
    rows: items.map((i) => [
      new Date(i.createdAt),
      i.partnerName ?? FREE_PROBE,
      i.author,
      i.channel ? CHANNEL_LABEL[i.channel] : null,
      i.keyId,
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
