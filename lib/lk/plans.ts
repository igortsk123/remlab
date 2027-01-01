// Задания партнёра для кабинета (экран «Задания»): список со статусами и сроком тура, «Ваш номер», «Снять».
// Партнёр видит только своё: каждый запрос — по id из сессии, чужое задание неотличимо от несуществующего. Файлы, ключи и текст объявления в ответ не идут.

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { iso, rows } from "@/lib/trial/sql";
import { NACHISLENO } from "@/lib/partner-api/limit";
import { CONFIRMED_SQL } from "@/lib/trial/buyer-gate";
import { authorOf } from "@/lib/admin/uploads-view";
import { PER_PAGE, buyerLink, shortId, type PlanFilter, type PlanStatus, type PlansQuery } from "@/lib/lk/plans-view";
import { tourPageUrl } from "@/lib/http/origin";
import { tryLoginOn } from "@/lib/partner-api/switch";
import { dogovorOf } from "@/lib/partner/dogovor";

export type PlanItem = {
  id: string;
  short: string;
  /** Что на экране в «Ваш номер»: свой текст партнёра, иначе номер из API (externalRef). */
  yourNumber: string;
  /** Свой текст партнёра (пусто — не задан), для окна правки. */
  label: string | null;
  createdAt: string;
  status: PlanStatus;
  /** Когда тур перестанет открываться (для «Готово» и «Истёк срок»), иначе null. */
  tourUntil: string | null;
  /** Целых дней до конца (округление вверх), для «Готово»; иначе null. */
  daysLeft: number | null;
  canRevoke: boolean;
  /** Готовое и не снятое: тур можно продлить ещё на 365 дней за 1 планировку из пакета (`extendTour`). */
  canExtend: boolean;
  /** Готовое и не снятое: «Чертёж» (SVG и JSON) открывается в кабинете (`/api/lk/plans/<id>/vector`). «Открыть тур» появится вместе с воротами тура для кабинета (Z124). */
  canVector: boolean;
  /** Старое задание кабинета (до миграции зоны А, `trial_jobs.legacy`): правится только из сессии кабинета; ссылка покупателя и «Изменить номер» работают как прежде. */
  legacy: boolean;
  /** Кто создал задание (имя сотрудника, иначе телефон; у ключа компании — «Ключ компании»); null — автор неизвестен (старое задание). */
  authorName: string | null;
  /** Откуда создано: `lk` (кабинет), `try` (/try за входом), `api`; null — старое задание без канала. */
  channel: "lk" | "try" | "api" | null;
  /** Агент подтвердил планировку («Подтвердить планировку»): после этого покупателю открывается ссылка тура у ручных каналов. */
  confirmed: boolean;
  /** Ссылка покупателя на тур (та же, что `tourUrl` в API) — только когда она уже работает; иначе null. */
  buyerUrl: string | null;
  /** Готовое задание, но агент ещё не нажал «Подтвердить планировку»: ссылка покупателя заработает после этого. */
  buyerWaits: boolean;
};

export type PlansResult = {
  items: PlanItem[];
  total: number;
  page: number;
  pages: number;
  /** Сколько заданий в каждом фильтре (без поиска) — число на выбранном чипе. */
  counts: Record<PlanFilter, number>;
  /** Лимит исчерпан — на экране красная полоса с кнопкой «Пополнить». */
  exhausted: boolean;
  /** Сколько планировок осталось в пакете: окно «Продлить тур» говорит, что спишется 1 и сколько останется. */
  remaining: number;
  /** Договора нет (то же `dogovorOf`, что на «Лимите»): «Пополнить пакет» в красной полосе неактивна (Z1976). */
  needContract: boolean;
  /** Партнёр остановлен: список только для чтения — без «Снять», «Продлить», «Ваш номер» и «Пополнить»; готовое смотрят и скачивают до конца срока. */
  readOnly: boolean;
};

/** Статус для экрана: «снято» партнёром и «срок вышел» (готовое, но результат уже просрочен — уборка ещё не пришла) — отдельные от статуса задания. */
const STATUS = sql`(case when j.partner_revoked_at is not null then 'revoked'
  when j.status = 'done' and j.result_expires_at < now() then 'expired' else j.status end)`;

const FILTER_SQL: Record<PlanFilter, SQL | null> = {
  all: null,
  done: sql`${STATUS} = 'done'`,
  busy: sql`j.status in ('queued', 'running') and j.partner_revoked_at is null`,
  failed: sql`j.status = 'failed' and j.partner_revoked_at is null`,
  expired: sql`${STATUS} = 'expired'`,
};

type Raw = {
  id: string; label: string | null; ref: string; created_at: string; status: PlanStatus; until: string | null; days_left: number | null; legacy: boolean;
  channel: string | null; staff_name: string | null; staff_phone: string | null; staff_id: string | null; confirmed: boolean;
};

function where(partnerId: string, q: PlansQuery, withFilter: boolean, scope: SQL): SQL {
  const c: SQL[] = [sql`j.partner_id = ${partnerId}`, scope];
  const f = withFilter ? FILTER_SQL[q.filter] : null;
  if (f) c.push(f);
  // поиск: начало нашего номера или кусок «Вашего номера» (свой текст или номер из API), без учёта регистра; без LIKE — спецзнаки не нужны
  if (withFilter && q.q) {
    c.push(sql`(starts_with(j.id, ${q.q}) or position(lower(${q.q}) in lower(coalesce(j.partner_label, '') || ' ' || coalesce(j.partner_ref, ''))) > 0)`);
  }
  return sql`where ${sql.join(c, sql` and `)}`;
}

/** `scope` — какие задания видит действующий (`lib/access/jobs.ts:jobScopeSql(actor, "j")`): администратор и бухгалтер — все задания компании, агент — только созданные им. */
export async function listPlans(partnerId: string, q: PlansQuery, readOnly = false, origin = "", scope: SQL = sql`true`): Promise<PlansResult> {
  const w = where(partnerId, q, true, scope);
  const [{ n } = { n: 0 }] = await rows<{ n: number }>(sql`select count(*)::int as n from trial_jobs j ${w}`);
  const pages = Math.max(1, Math.ceil(n / PER_PAGE));
  const page = Math.min(q.page, pages);
  const [list, cnt, lim, own] = await Promise.all([
    rows<Raw>(sql`select j.id, j.partner_label as label, coalesce(j.partner_ref, '') as ref, ${iso(sql`j.created_at`)} as created_at, ${STATUS} as status, j.legacy as legacy,
        j.source_channel as channel, nullif(trim(coalesce(s.name, '')), '') as staff_name, s.phone as staff_phone, j.created_by_staff_id as staff_id, ${CONFIRMED_SQL} as confirmed,
        case when ${STATUS} in ('done', 'expired') then ${iso(sql`j.result_expires_at`)} end as until,
        case when ${STATUS} = 'done' then ceil(extract(epoch from (j.result_expires_at - now())) / 86400)::int end as days_left
      from trial_jobs j left join partner_staff s on s.id = j.created_by_staff_id ${w} order by j.created_at desc, j.id limit ${PER_PAGE} offset ${(page - 1) * PER_PAGE}`),
    rows<Record<PlanFilter, number>>(sql`select count(*)::int as "all",
        count(*) filter (where ${STATUS} = 'done')::int as "done",
        count(*) filter (where j.status in ('queued', 'running') and j.partner_revoked_at is null)::int as "busy",
        count(*) filter (where j.status = 'failed' and j.partner_revoked_at is null)::int as "failed",
        count(*) filter (where ${STATUS} = 'expired')::int as "expired"
      from trial_jobs j where j.partner_id = ${partnerId} and ${scope}`),
    rows<{ remaining: number; total: number }>(sql`select coalesce(sum(qty), 0)::int as remaining,
        coalesce(sum(qty) filter (where ${NACHISLENO}), 0)::int as total from partner_limit_ledger where partner_id = ${partnerId}`),
    rows<{ contract_no: string | null; contract_date: string | null }>(sql`select contract_no, to_char(contract_date, 'YYYY-MM-DD') as contract_date from partners where id = ${partnerId}`),
  ]);
  const tryLogin = tryLoginOn();
  const items = list.map((x): PlanItem => {
    const channel = x.channel === "lk" || x.channel === "try" || x.channel === "api" ? x.channel : null;
    const buyer = buyerLink({ status: x.status, channel, legacy: x.legacy === true, confirmed: x.confirmed === true }, tryLogin);
    return {
    id: x.id,
    short: shortId(x.id),
    yourNumber: x.label ?? x.ref,
    label: x.label,
    createdAt: x.created_at,
    status: x.status,
    tourUntil: x.until,
    daysLeft: x.days_left,
    canRevoke: !readOnly && x.status === "done",
    canExtend: !readOnly && x.status === "done",
    canVector: x.status === "done",
    legacy: x.legacy === true,
    channel,
    authorName: authorOf(x.channel === "api" ? "api" : x.channel === "try" ? "try" : null, { id: x.staff_id === null ? null : Number(x.staff_id), name: x.staff_name, phone: x.staff_phone }),
    confirmed: x.confirmed === true,
    buyerUrl: buyer === "ready" && origin ? tourPageUrl(origin, x.id) : null,
    buyerWaits: buyer === "waits",
  };
  });
  return {
    items,
    total: n,
    page,
    pages,
    counts: cnt[0] ?? { all: 0, done: 0, busy: 0, failed: 0, expired: 0 },
    exhausted: !readOnly && (lim[0]?.total ?? 0) > 0 && (lim[0]?.remaining ?? 0) <= 0,
    remaining: Math.max(0, lim[0]?.remaining ?? 0),
    needContract: dogovorOf(own[0]?.contract_no, own[0]?.contract_date) === null,
    readOnly,
  };
}

/** «Ваш номер» своего задания. label null — вернуть номер из API. Нет такого (или чужое) — false. */
export async function setLabel(partnerId: string, id: string, label: string | null): Promise<boolean> {
  const r = await rows<{ id: string }>(sql`update trial_jobs set partner_label = ${label} where id = ${id} and partner_id = ${partnerId} returning id`);
  return r.length === 1;
}

export type RevokeResult = "ok" | "not_found" | "not_done";

/** «Снять публикацию»: только готовое задание своего партнёра. Результат и тур закрываются сразу (так же, как делает суточная уборка по сроку:
 *  статус `expired`, данные стёрты; файл и папку данных страницы уборка заберёт следующим проходом), в списке остаётся строка «Снято».
 *  Лимит не возвращается: повторная отправка спишет новую планировку. Уже снятое и не готовое (в очереди, ошибка, срок вышел) — `not_done`. */
export async function revokePlan(partnerId: string, id: string): Promise<RevokeResult> {
  return db().transaction(async (tx) => {
    const q = async <T>(s: SQL) => (await tx.execute(s)) as unknown as T[];
    const [j] = await q<{ status: string; revoked: boolean }>(sql`select status, partner_revoked_at is not null as revoked from trial_jobs
      where id = ${id} and partner_id = ${partnerId} for update`);
    if (!j) return "not_found";
    if (j.status !== "done" || j.revoked) return "not_done";
    await tx.execute(sql`update trial_jobs set status = 'expired', result = null, result_hash = null, listing_text = null, preview_path = null,
        uluchsh_path = null, zadaniya = null, input_hash = null, error_detail = null, lease_token = null, bundle_version = 0, bundle_hash = null,
        result_expires_at = now(), expires_at = least(coalesce(expires_at, now()), now()), partner_revoked_at = now()
      where id = ${id} and partner_id = ${partnerId}`);
    return "ok";
  });
}
