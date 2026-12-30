// Отчёт владельца «Ссылки покупателей» (Z149 шаг 4, Z177 зона З; kontrakt-z.md § 6–7, план `T-20261230-z149/plan.md` § 3–4): воронка по ссылкам, таблица ссылок (строка = задание),
// карточка одной ссылки. Только чтение; доступ — владелец (`isAdminRequest` в ручке). Один общий фильтр «тестовых» (`scope.ts:testWhere`) на все запросы.
// Считаем ссылки и визиты, не людей; IP покупателя не пишем и не показываем (вопрос владельцу A, решения нет). Сырые sid наружу не отдаём — только порядковый номер визита.

import { sql } from "drizzle-orm";
import { rows } from "@/lib/trial/sql";
import { FROM, MIN_DATA, VISITS_CAP, dayFacts, staffLabels, summarize, visitFacts, type DayFact, type JobFact, type Summary } from "@/lib/usage/queries";
import { CAPTION } from "@/lib/usage/partner-report";
import { scopeWhere, windowOf, type Scope, type Win } from "@/lib/usage/scope";

/** Потолки: строк в таблице ссылок (по умолчанию / наибольшее по запросу), ссылок в одном чтении для воронки, визитов и событий в карточке. */
export const TABLE_DEFAULT = 100;
export const TABLE_MAX = 200;
export const LINKS_CAP = 5000;
export const CARD_VISITS_MAX = 50;
export const CARD_EVENTS_MAX = 500;

export type LinkFact = {
  id: string; partnerId: string | null; partnerName: string | null; staffId: number | null; channel: string | null; status: string; isTest: boolean;
  createdAt: string; expiresAt: string | null; published: boolean;
  visits: number; rooms: number; views: number; replaces: number; shop: number; copied: number; activeSec: number; lastVisitAt: string | null;
};
type LinkRow = {
  id: string; partner_id: string | null; partner_name: string | null; staff_id: number | null; channel: string | null; status: string; is_test: boolean;
  created_at: Date | string; result_expires_at: Date | string | null; live: boolean;
  visits: number; rooms: number; views: number; replaces: number; shop: number; copied: number; last_visit: Date | string | null;
  pub_at: Date | string | null; rev_at: Date | string | null; active: number;
};
const t = (v: Date | string | null) => (v ? new Date(v).getTime() : 0);
const isoOf = (v: Date | string | null) => (v ? new Date(v).toISOString() : null);

/** Ссылки окна: задания со статусом «готово» (у них есть ссылка покупателя), по одной строке на задание. Не больше `cap + 1` строк (лишняя — признак «обрезано»). */
export async function linkFacts(s: Scope, w: Win, cap = LINKS_CAP): Promise<LinkFact[]> {
  const r = await rows<LinkRow>(sql`select v.job_id as id, v.partner_id, p.name as partner_name, v.staff_id, v.channel, v.status,
      (v.is_test or coalesce(p.mode = 'test', false)) as is_test, v.created_at, v.result_expires_at,
      (v.status = 'done' and v.partner_revoked_at is null and v.result_expires_at > now()) as live,
      coalesce(ev.visits, 0) as visits, coalesce(ev.rooms, 0) as rooms, coalesce(ev.views, 0) as views, coalesce(ev.replaces, 0) as replaces,
      coalesce(ev.shop, 0) as shop, coalesce(ev.copied, 0) as copied, ev.last_visit, ev.pub_at, ev.rev_at, coalesce(act.sec, 0) as active
    ${FROM}
    left join lateral (select count(*) filter (where e.event = 'buyer.open')::int as visits,
        count(*) filter (where e.event = 'buyer.room_view')::int as rooms,   -- как у отчёта компании: открытий комнат по визитам (Админ = кабинет)
        count(*) filter (where e.event in ('buyer.room_view', 'buyer.view_3d', 'buyer.photo_view'))::int as views,
        count(*) filter (where e.event = 'product.replace')::int as replaces, count(*) filter (where e.event = 'shop.click')::int as shop,
        count(*) filter (where e.event = 'tour.link_copied')::int as copied, max(e.at) filter (where e.event = 'buyer.open') as last_visit,
        max(e.at) filter (where e.event = 'tour.published') as pub_at, max(e.at) filter (where e.event = 'tour.revoked') as rev_at
      from usage_events e where e.job_id = v.job_id) ev on true
    left join lateral (select coalesce(sum(m.mx), 0)::int as sec from (select max((q.meta->>'activeSec')::int) as mx from usage_events q
      where q.job_id = v.job_id and q.event = 'buyer.pulse' group by q.sid) m) act on true
    where ${scopeWhere(s, w)} and v.status = 'done' order by v.created_at desc, v.job_id limit ${cap + 1}`);
  return r.map((x) => ({
    id: x.id, partnerId: x.partner_id, partnerName: x.partner_name, staffId: x.staff_id, channel: x.channel, status: x.status, isTest: x.is_test,
    createdAt: new Date(x.created_at).toISOString(), expiresAt: isoOf(x.result_expires_at),
    published: x.live && !!x.pub_at && (!x.rev_at || t(x.rev_at) < t(x.pub_at)),
    visits: x.visits, rooms: x.rooms, views: x.views, replaces: x.replaces, shop: x.shop, copied: x.copied, activeSec: x.active, lastVisitAt: isoOf(x.last_visit),
  }));
}

export type DeviceShare = { mobile: number; tablet: number; desktop: number; unknown: number };
/** Визиты по классу устройства (число визитов `buyer.open`), те же задания окна. */
export async function deviceFacts(s: Scope, w: Win): Promise<DeviceShare> {
  const r = await rows<{ device: string | null; n: number }>(sql`select o.device, count(*)::int as n from usage_events o
    where o.event = 'buyer.open' and o.job_id in (select v.job_id ${FROM} where ${scopeWhere(s, w)} and v.status = 'done') group by o.device`);
  const out: DeviceShare = { mobile: 0, tablet: 0, desktop: 0, unknown: 0 };
  for (const x of r) out[x.device === "mobile" || x.device === "tablet" || x.device === "desktop" ? x.device : "unknown"] += x.n;
  return out;
}

// ——— чистая сборка (без базы) ———

export type FunnelStep = { key: "published" | "visited" | "viewed" | "replaced" | "shop"; n: number; ofPrev: number | null; ofPublished: number | null };
const share = (n: number, d: number) => (d ? Math.round((n / d) * 1000) / 10 : null);

/** Воронка «опубликовано → открыли → смотрели → меняли мебель → перешли в магазин». Ступени ВЛОЖЕННЫЕ: ссылка попадает на ступень, только если прошла все прежние
 *  (поэтому доля от предыдущей всегда ≤ 100 %). Тип «смотрели» = комната, 3D или фото. Простые числа без вложенности — в `Summary` и таблице ссылок. */
export function funnelOf(links: LinkFact[]): FunnelStep[] {
  const pub = links.filter((l) => l.published);
  const vis = pub.filter((l) => l.visits > 0), view = vis.filter((l) => l.views > 0), rep = view.filter((l) => l.replaces > 0), shop = rep.filter((l) => l.shop > 0);
  const steps: [FunnelStep["key"], number][] = [["published", pub.length], ["visited", vis.length], ["viewed", view.length], ["replaced", rep.length], ["shop", shop.length]];
  return steps.map(([key, n], i) => ({ key, n, ofPrev: i === 0 ? null : share(n, steps[i - 1]![1]), ofPublished: i === 0 ? null : share(n, steps[0]![1]) }));
}

export type LinkLine = {
  id: string; partner: string; partnerId: string | null; agent: string; channel: string; createdAt: string; expiresAt: string | null; published: boolean; test: boolean;
  visits: number; repeatVisits: number; activeSec: number; rooms: number; replaces: number; shop: number; copied: boolean; lastVisitAt: string | null; link: string | null;
};
export const CHANNEL_NAME: Record<string, string> = { lk: "Кабинет", try: "Сайт", api: "API" };

/** Строки таблицы: сначала те, где недавно были визиты (последний визит ↓), потом без визитов по дате создания ↓; не больше `limit`. */
export function tableOf(links: LinkFact[], names: Map<string, string>, limit: number): { lines: LinkLine[]; more: number } {
  const key = (l: LinkFact) => (l.lastVisitAt ? t(l.lastVisitAt) : -1);
  const sorted = [...links].sort((a, b) => key(b) - key(a) || t(b.createdAt) - t(a.createdAt) || (a.id < b.id ? -1 : 1));
  const lines = sorted.slice(0, limit).map((l): LinkLine => ({
    id: l.id, partner: l.partnerName ?? "без компании", partnerId: l.partnerId, agent: l.staffId === null ? "без автора" : names.get(`${l.partnerId}:${l.staffId}`) ?? `№${l.staffId}`,
    channel: CHANNEL_NAME[l.channel ?? ""] ?? "—", createdAt: l.createdAt, expiresAt: l.expiresAt, published: l.published, test: l.isTest,
    visits: l.visits, repeatVisits: Math.max(0, l.visits - 1), activeSec: l.activeSec, rooms: l.rooms, replaces: l.replaces, shop: l.shop, copied: l.copied > 0,
    lastVisitAt: l.lastVisitAt, link: l.published ? `/try/${l.id}/tour` : null,
  }));
  return { lines, more: Math.max(0, links.length - lines.length) };
}

export type AdminParams = { partner: string | null; agent: number | null; from: string | null; to: string | null; test: boolean; job: string | null; limit: number };
export type ParamError = "bad_partner" | "bad_agent" | "bad_test" | "bad_job" | "bad_limit";

/** Параметры запроса владельца: строгая проверка, лишнее — отказ (400), не молчаливая подмена. `test=1` — считать и тестовые; пусто/0 — без них. */
export function parseAdminParams(q: URLSearchParams): AdminParams | { error: ParamError } {
  const partner = q.get("partner") || null, agent = q.get("agent") || null, test = q.get("test"), job = q.get("job") || null, lim = q.get("limit");
  if (partner !== null && !/^[A-Za-z0-9_.:-]{1,80}$/.test(partner)) return { error: "bad_partner" };
  if (agent !== null && !/^\d{1,9}$/.test(agent)) return { error: "bad_agent" };
  if (test !== null && test !== "" && test !== "0" && test !== "1") return { error: "bad_test" };
  if (job !== null && !/^[A-Za-z0-9_-]{1,64}$/.test(job)) return { error: "bad_job" };
  if (lim !== null && lim !== "" && !/^\d{1,3}$/.test(lim)) return { error: "bad_limit" };
  const limit = lim ? Math.min(TABLE_MAX, Math.max(1, Number(lim))) : TABLE_DEFAULT;
  return { partner, agent: agent === null ? null : Number(agent), from: q.get("from"), to: q.get("to"), test: test === "1", job, limit };
}

export type AdminUsage = {
  ok: true; window: { from: string; to: string }; caption: string; test: boolean; partner: string | null;
  summary: Summary & { links: number }; devices: DeviceShare; funnel: FunnelStep[]; days: DayFact[];
  partnerOptions: { id: string; name: string }[]; agentOptions: { id: number; label: string }[];
  table: LinkLine[]; tableMore: number; limits: { table: number; links: number; visits: number }; truncated: { links: boolean; visits: boolean };
};
const dayStr = (d: Date) => d.toISOString().slice(0, 10);

export async function buildAdminUsage(p: AdminParams, now = new Date(), tz = process.env.USAGE_TZ || "Europe/London"): Promise<AdminUsage> {
  const win = windowOf(p.from, p.to, now);
  const scope: Scope = { partnerId: p.partner ?? undefined, staffId: p.agent ?? undefined, test: p.test ? "all" : "real", partnerModeIsTest: true };
  const [raw, visits, devices, days, partners] = await Promise.all([
    linkFacts(scope, win), visitFacts(scope, win), deviceFacts(scope, win), dayFacts(scope, now, tz),
    rows<{ id: string; name: string }>(sql`select id, name from partners order by name, id limit 500`),
  ]);
  const links = raw.slice(0, LINKS_CAP);
  const staff = p.partner ? await staffLabels(p.partner) : [];
  const names = new Map<string, string>();
  for (const l of links) if (l.partnerId && l.staffId !== null && !names.has(`${l.partnerId}:${l.staffId}`)) names.set(`${l.partnerId}:${l.staffId}`, "");
  if (names.size) await labelsFor(names);
  const { lines, more } = tableOf(links, names, p.limit);
  // сводка — тем же `summarize`, что у кабинета компании; «создано» для владельца = ссылки (задания «готово»), поэтому факты строим из тех же ссылок
  const asJobs: JobFact[] = links.map((l) => ({ id: l.id, partnerId: l.partnerId, staffId: l.staffId, channel: l.channel, status: l.status, createdAt: l.createdAt, expiresAt: l.expiresAt,
    published: l.published, visits: l.visits, rooms: l.rooms, shop: l.shop, refunded: false, errorCode: null }));
  const sum = summarize(asJobs, visits);
  return {
    ok: true, window: { from: dayStr(win.from), to: dayStr(new Date(win.to.getTime() - 1)) }, caption: CAPTION, test: p.test, partner: p.partner,
    summary: { ...sum, links: links.length, fewData: links.length < MIN_DATA || visits.length < MIN_DATA }, devices, funnel: funnelOf(links), days,
    partnerOptions: partners, agentOptions: staff, table: lines, tableMore: more,
    limits: { table: p.limit, links: LINKS_CAP, visits: VISITS_CAP }, truncated: { links: raw.length > LINKS_CAP, visits: visits.length >= VISITS_CAP },
  };
}

/** Подписи авторов для таблицы: одним запросом по всем (компания, сотрудник) из строк — только начало почты или конец телефона. */
async function labelsFor(names: Map<string, string>): Promise<void> {
  const ids = [...new Set([...names.keys()].map((k) => Number(k.split(":").pop())))];
  const r = await rows<{ id: string; partner_id: string; email: string | null; phone: string | null }>(sql`select id, partner_id, email, phone from partner_staff where id in (${sql.join(ids.map((i) => sql`${i}`), sql`, `)})`);
  for (const x of r) {
    const k = `${x.partner_id}:${x.id}`;
    if (names.has(k)) names.set(k, x.email ? x.email.split("@")[0]!.slice(0, 24) : x.phone ? `…${x.phone.slice(-4)}` : `№${x.id}`);
  }
  for (const [k, v] of names) if (!v) names.delete(k);
}

// ——— карточка ссылки ———

export type CardEvent = { at: string; kind: "room" | "view3d" | "photo" | "product" | "replace" | "shop"; roomKey?: string; itemId?: string; from?: string; host?: string; n?: number };
export type CardVisit = { n: number; at: string; device: string | null; lang: string | null; activeSec: number | null; events: CardEvent[] };
export type LinkCard = {
  ok: true; id: string; partner: { id: string | null; name: string | null }; agent: string; channel: string; status: string; test: boolean; createdAt: string; expiresAt: string | null;
  published: boolean; publishedAt: string | null; revokedAt: string | null; copiedAt: string[]; copiedMore: number;
  visits: CardVisit[]; visitsMore: number; truncated: boolean; caption: string;
  /** Всего визитов и копирований — числа видны всем сотрудникам Админа; сама история (`visits`, `copiedAt`) — только владельцу, остальным пусто и `visitsHidden: true`. */
  visitsTotal: number; copiedTotal: number; visitsHidden?: boolean;
};
type EvRow = { at: Date | string; event: string; sid: string | null; room_key: string | null; item_id: string | null; device: string | null; meta: Record<string, unknown> | null };
const KIND: Record<string, CardEvent["kind"]> = {
  "buyer.room_view": "room", "buyer.view_3d": "view3d", "buyer.photo_view": "photo", "product.open": "product", "product.replace": "replace", "shop.click": "shop",
};

/** Хронология визитов из строк событий (чистая): визит = sid, номер — по времени первого `buyer.open` (события без открытия — в конец, со своим номером); sid наружу не уходит. */
export function visitsOf(events: EvRow[]): { visits: CardVisit[]; copied: string[]; publishedAt: string | null; revokedAt: string | null } {
  const by = new Map<string, { open: EvRow | null; first: number; pulse: number | null; evs: CardEvent[] }>();
  const copied: string[] = [];
  let publishedAt: string | null = null, revokedAt: string | null = null;
  for (const e of events) {
    const at = new Date(e.at).toISOString();
    if (e.event === "tour.link_copied") { copied.push(at); continue; }
    if (e.event === "tour.published") { publishedAt = at; continue; }
    if (e.event === "tour.revoked") { revokedAt = at; continue; }
    if (!e.sid || !e.event.match(/^(buyer|product|shop)\./)) continue;
    const v = by.get(e.sid) ?? { open: null, first: t(e.at), pulse: null, evs: [] };
    if (e.event === "buyer.open") v.open = e;
    else if (e.event === "buyer.pulse") { const s = Number(e.meta?.activeSec); if (Number.isFinite(s)) v.pulse = Math.max(v.pulse ?? 0, s); }
    else if (KIND[e.event]) {
      const m = e.meta ?? {};
      v.evs.push({ at, kind: KIND[e.event]!, ...(e.room_key ? { roomKey: e.room_key } : {}), ...(e.item_id ? { itemId: e.item_id } : {}),
        ...(typeof m.from === "string" ? { from: m.from } : {}), ...(typeof m.host === "string" ? { host: m.host } : {}), ...(typeof m.n === "number" ? { n: m.n } : {}) });
    }
    v.first = Math.min(v.first, t(e.at));
    by.set(e.sid, v);
  }
  const list = [...by.values()].sort((a, b) => (a.open ? 0 : 1) - (b.open ? 0 : 1) || a.first - b.first);
  const visits = list.map((v, i): CardVisit => ({
    n: i + 1, at: new Date(v.open ? t(v.open.at) : v.first).toISOString(), device: v.open?.device ?? null,
    lang: typeof v.open?.meta?.lang === "string" ? (v.open!.meta!.lang as string) : null, activeSec: v.pulse, events: v.evs.sort((a, b) => t(a.at) - t(b.at)),
  }));
  return { visits, copied, publishedAt, revokedAt };
}

/** Карточка одной ссылки (задание `id`): хронология визитов и что смотрели/меняли/куда перешли. null — такого задания нет. Тестовых не скрываем: прямой адрес. */
export async function buildLinkCard(id: string): Promise<LinkCard | null> {
  const [j] = await rows<{ id: string; partner_id: string | null; partner_name: string | null; staff_id: number | null; channel: string | null; status: string; is_test: boolean;
    created_at: Date | string; result_expires_at: Date | string | null; live: boolean }>(sql`select v.job_id as id, v.partner_id, p.name as partner_name, v.staff_id, v.channel, v.status,
      (v.is_test or coalesce(p.mode = 'test', false)) as is_test, v.created_at, v.result_expires_at,
      (v.status = 'done' and v.partner_revoked_at is null and v.result_expires_at > now()) as live ${FROM} where v.job_id = ${id}`);
  if (!j) return null;
  const ev = await rows<EvRow>(sql`select e.at, e.event, e.sid, e.room_key, e.item_id, e.device, e.meta from usage_events e where e.job_id = ${id}
    and e.event in ('tour.published', 'tour.revoked', 'tour.link_copied', 'buyer.open', 'buyer.pulse', 'buyer.room_view', 'buyer.view_3d', 'buyer.photo_view', 'product.open', 'product.replace', 'shop.click')
    order by e.at, e.id limit ${CARD_EVENTS_MAX + 1}`);
  const truncated = ev.length > CARD_EVENTS_MAX;
  const { visits, copied, publishedAt, revokedAt } = visitsOf(ev.slice(0, CARD_EVENTS_MAX));
  let agent = "без автора";
  if (j.staff_id !== null && j.partner_id) agent = (await staffLabels(j.partner_id)).find((x) => x.id === j.staff_id)?.label ?? `№${j.staff_id}`;
  return {
    ok: true, id: j.id, partner: { id: j.partner_id, name: j.partner_name }, agent, channel: CHANNEL_NAME[j.channel ?? ""] ?? "—", status: j.status, test: j.is_test,
    createdAt: new Date(j.created_at).toISOString(), expiresAt: isoOf(j.result_expires_at),
    published: j.live && !!publishedAt && (!revokedAt || t(revokedAt) < t(publishedAt)), publishedAt, revokedAt,
    copiedAt: copied.slice(0, 20), copiedMore: Math.max(0, copied.length - 20), visits: visits.slice(0, CARD_VISITS_MAX), visitsMore: Math.max(0, visits.length - CARD_VISITS_MAX), truncated, caption: CAPTION,
    visitsTotal: visits.length, copiedTotal: copied.length,
  };
}

/** Карточка для сотрудника Админа, не владельца (Z149-s5, ответ Astra 30.12 п.3): свойства и числа — да; подробная история визитов и действий (что смотрел, что менял, когда копировали) — нет, вырезается на сервере. */
export function forStaff(card: LinkCard): LinkCard {
  return { ...card, visits: [], visitsMore: 0, copiedAt: [], copiedMore: 0, truncated: false, visitsHidden: true };
}
