// HTTP-обвязка лимитов: адрес клиента и ответ 429/503 простым текстом (план b2b-01).

import { NextResponse } from "next/server";
import { checkLimits, PRESETS, type LimitResult, type Rule } from "@/lib/ratelimit";
import { isNodeIp, nodeFactor, parseNodes, taucloudClient, taucloudOn } from "@/lib/ratelimit/taucloud";

/** Адрес клиента. Caddy без trusted_proxies ЗАМЕНЯЕТ X-Forwarded-For реальным адресом,
 *  подделать первое значение снаружи нельзя. Без заголовка (локально) — "local".
 *  За выключателем `TAUCLOUD_REAL_IP=1` (по умолчанию выкл.) — вход через узлы Taucloud: адрес человека из цепочки справа, узлы пропускаются (`lib/ratelimit/taucloud.ts`). */
export function clientIp(h: Headers, env = process.env): string {
  const t = taucloudClient(h, env);
  if (t) return t.ip;
  const first = (h.get("x-forwarded-for") ?? "").split(",")[0]?.trim();
  return first || h.get("x-real-ip") || "local";
}

// ── Русский вход `ruapi.*` (Z101-Г, Astra v3.6 § 6.2; владелец ❓229: адрес посетителя через вход не передаём, в журнале его нет) ──────
// Через вход `proxy` все запросы приходят с ОДНОГО адреса (адрес самого входа): лимит «с адреса» стал бы одним на всю Россию. Поэтому на имени `ruapi.*`:
//   1. счёт по КОДУ ПОСЕТИТЕЛЯ — его ставит `embed.js`, на сервер идёт заголовком `X-Visitor-Id`; формат — ровно 32 hex, иначе заголовка «нет»;
//      ключ `ru:v:<код>`, лимиты те же, что у обычного имени (у каждого посетителя своя корзина);
//   2. нет кода или он битый — ОБЩАЯ корзина имени `ru:none` (лимит ×`RUAPI_NONE_FACTOR`, 5);
//   3. ОБЩИЙ ПОТОЛОК ИМЕНИ `ru-agg:*` (×`RUAPI_NAME_FACTOR`, 20) — выдуманные коды не отключают лимит: сто кодов одного человека упрутся в него.
// Платные суточные потолки (`paid:*`) не расширяются и общие для всех, как были. Прямой `api.*` и основное имя — БЕЗ изменений (счёт по адресу).
// Имена русского входа — `RUAPI_HOSTS` (через запятую, по умолчанию `ruapi.rem-lab.online`). Адрес входа и код в журнал не пишем.
const ruHosts = (env = process.env): string[] =>
  (env.RUAPI_HOSTS ?? "ruapi.rem-lab.online").split(",").map((x) => x.trim().toLowerCase()).filter(Boolean);
const factor = (name: string, dflt: number, env = process.env): number => {
  const v = Number(env[name]);
  return Number.isFinite(v) && v >= 1 ? Math.floor(v) : dflt;
};
const VISITOR = /^[0-9a-f]{32}$/;

/** Имя русского входа из заголовка Host (Caddy отдаёт его приложению как есть); `null` — запрос не с русского входа. */
export function ruEntryHost(h: Headers, env = process.env): string | null {
  const host = (h.get("host") ?? "").split(",")[0]!.trim().toLowerCase().replace(/:\d+$/, "");
  return host !== "" && ruHosts(env).includes(host) ? host : null;
}
export const isRuEntry = (h: Headers, env = process.env): boolean => ruEntryHost(h, env) !== null;

/** Код посетителя из `X-Visitor-Id`; не 32 hex — `null`. */
export function visitorId(h: Headers): string | null {
  const v = (h.get("x-visitor-id") ?? "").trim().toLowerCase();
  return VISITOR.test(v) ? v : null;
}

export type LimitSubject = {
  /** ключ счёта: адрес (как было) или `ru:v:<код>` / `ru:none` на русском входе */
  key: string;
  /** адрес, с которого пришёл запрос (на русском входе — адрес самого входа; в журнал и дальше не идёт) */
  ip: string;
  /** имя русского входа или `null` */
  ru: string | null;
  /** `ip` — по адресу (как было); `visitor` — по коду посетителя; `none` — общая корзина имени */
  by: "ip" | "visitor" | "none";
};

export function limitSubject(h: Headers, env = process.env): LimitSubject {
  const ip = clientIp(h, env);
  const ru = ruEntryHost(h, env);
  if (!ru) return { key: ip, ip, ru: null, by: "ip" };
  const v = visitorId(h);
  return v ? { key: `ru:v:${v}`, ip, ru, by: "visitor" } : { key: "ru:none", ip, ru, by: "none" };
}

/** Что отдавать сервису кадров как «адрес человека» (`x-forwarded-for` приложение → сервис, он считает свой лимит по этой строке): на русском входе —
 *  ключ посетителя (`ru:…`, адрес входа не уходит), иначе адрес (`local` — пусто, как было). Сервис принимает `ru:…` только от приложения: Caddy снаружи
 *  ЗАМЕНЯЕТ заголовок реальным адресом, подделать `ru:` с улицы нельзя. */
export function forwardKey(h: Headers, env = process.env): string {
  const s = limitSubject(h, env);
  return s.ru ? s.key : s.ip === "local" ? "" : s.ip;
}

/** Taucloud (выключатель `TAUCLOUD_REAL_IP=1`): адрес остался адресом узла (заголовка нет/сломан) — тысячи людей на одном адресе; лимит «с адреса» шире в `TAUCLOUD_NODE_FACTOR` раз
 *  (50, как 80 → 4000 у SecRep). Платные суточные потолки (`paid:*`) не расширяются. Выключено или адрес не узла — правила те же, что были (тот же объект). */
function widenForNode(ip: string, base: { paid: boolean; rules: Rule[] }, env: NodeJS.ProcessEnv): { paid: boolean; rules: Rule[] } {
  if (!taucloudOn(env) || !isNodeIp(ip, parseNodes(env.TAUCLOUD_NODES))) return base;
  const f = nodeFactor(env);
  return { paid: base.paid, rules: base.rules.map((r) => (r.key.startsWith("paid:") ? r : { ...r, limit: r.limit * f })) };
}

/** Правила лимита запроса: обычные имена — как раньше (по адресу); русский вход — по коду посетителя + общий потолок имени. */
export function rulesFor(h: Headers, preset: keyof typeof PRESETS, env = process.env): { paid: boolean; rules: Rule[] } {
  const s = limitSubject(h, env);
  const base = PRESETS[preset](s.key);
  if (!s.ru) return widenForNode(s.ip, base, env);
  const wide = s.by === "none" ? factor("RUAPI_NONE_FACTOR", 5, env) : 1;
  const own = base.rules.map((r) => (r.key.startsWith("paid:") ? r : { ...r, limit: r.limit * wide }));
  const cap = PRESETS[preset](s.ru).rules.filter((r) => !r.key.startsWith("paid:"))
    .map((r) => ({ key: `ru-agg:${r.key}`, limit: r.limit * factor("RUAPI_NAME_FACTOR", 20, env), windowSec: r.windowSec }));
  return { paid: base.paid, rules: [...cap, ...own] };
}

const TEXT: Record<Exclude<LimitResult, { ok: true }>["reason"], string> = {
  rate: "Слишком много запросов подряд. Подождите немного и попробуйте снова.",
  daily_cap: "На сегодня лимит таких запросов исчерпан. Попробуйте завтра.",
  unavailable: "Сервис временно недоступен. Попробуйте через минуту.",
};

export function limitResponse(r: Exclude<LimitResult, { ok: true }>): Response {
  return NextResponse.json(
    { ok: false, error: "rate_limited", message: TEXT[r.reason] },
    { status: r.reason === "unavailable" ? 503 : 429, headers: { "Retry-After": String(r.retryAfterSec) } },
  );
}

/** Проверить лимит маршрута: `null` — можно продолжать, иначе готовый ответ 429/503. */
export async function guard(req: Request, preset: keyof typeof PRESETS): Promise<Response | null> {
  const r = await checkLimits(rulesFor(req.headers, preset));
  return r.ok ? null : limitResponse(r);
}
