// «Админ → Все загрузки» (макет T-20261223-lk-dizajn, кадры 5, 5б): подписи, разбор фильтров, «Chrome 131 · Windows», выгрузка.
// Чистые функции без базы — файл уходит и в браузер, и на сервер (тест `tests/unit/lk-admin-uploads.test.ts`).

/** `revoked` — партнёр снял публикацию (`trial_jobs.partner_revoked_at`): в базе статус остаётся `done`, а в админке задание — «Снято», как в «Заданиях» партнёра. */
export type UploadStatus = "queued" | "running" | "done" | "failed" | "cancelled" | "expired" | "revoked";
/** yes — агент нажал «Подтвердить планировку»; no — ждёт подтверждения; open — у задания нет ключа агента, ссылка покупателя открыта сразу. */
export type Activation = "yes" | "no" | "open";
export type Period = "today" | "7d" | "30d" | "all";

export const PER_PAGE = 20;
export const EXPORT_MAX = 5000;

export const STATUS_LABEL: Record<UploadStatus, string> = {
  done: "Готово",
  running: "В работе",
  queued: "В очереди",
  failed: "Ошибка",
  cancelled: "Отменено",
  expired: "Истёк срок",
  revoked: "Снято",
};
export const ACTIVATION_LABEL: Record<Activation, string> = { yes: "Активирована", no: "Не активирована", open: "Открыта" };
/** Что значит «Не активирована» простыми словами (карточка загрузки, владелец TG 6004): ссылка покупателя ещё не работает. */
/** Номер объявления, которым подписывают свои проверки (z130-…, test-…, proba-…): такое задание в админке — «тест» (регулярка Postgres, без учёта регистра). */
export const TEST_REF_RE = "^(z[0-9]+|test|proba|probe|stend)[-_ ]";

/** Как называется в админке задание, которое человек сам загрузил на странице /try (без партнёра и без ключа API). Одно место: список, карточка, журнал, выгрузка. */
export const FREE_PROBE = "Сайт /try (без партнёра)";
/** Канал, которым пришло задание (`trial_jobs.source_channel`, Z177): ключ API / загрузка в кабинете / /try со входом / /try без входа. */
export type JobChannel = "api" | "lk" | "try" | "public";
export const CHANNEL_LABEL: Record<JobChannel, string> = { api: "API", lk: "Кабинет", try: "Сайт /try", public: "Сайт /try" };
/** Z177-n78 (TG 688): колонка «Откуда» в «Загрузках» — КАК пришло задание, по-человечески (хвост ключа API — только в подсказке и карточке). */
export const ORIGIN_LABEL: Record<JobChannel, string> = { api: "API-ключ партнёра", lk: "Кабинет", try: "Сайт", public: "Сайт" };
export const isChannel = (v: unknown): v is JobChannel => v === "api" || v === "lk" || v === "try" || v === "public";

/** Кто загрузил: сотрудник (имя, нет имени — номер), ключ компании (API без сотрудника), посетитель сайта; задание до миграции (канала нет) — null (прочерк). */
export function authorOf(channel: JobChannel | null, staff: { id: number | null; name: string | null; phone: string | null }): string | null {
  if (staff.id !== null) return staff.name ?? staff.phone ?? `сотрудник №${staff.id}`;
  if (channel === "api") return "Ключ компании";
  if (channel === "public" || channel === "try") return "Посетитель сайта";
  return null;
}

export const BUYER_NOT_ACTIVE = "Ссылка покупателя не активирована — агент ещё не нажал «Подтвердить планировку».";
export const PERIOD_LABEL: Record<Period, string> = { today: "Сегодня", "7d": "7 дней", "30d": "30 дней", all: "Всё время" };

const STATUSES = Object.keys(STATUS_LABEL) as UploadStatus[];
const PERIODS = Object.keys(PERIOD_LABEL) as Period[];

/** Фильтр «Чтение» (Z177-n78): подписка / платное API / запись (из записи и из кэша). */
export type ReadFilter = "all" | "subscription" | "api" | "record";
export const READ_FILTER_LABEL: Record<ReadFilter, string> = { all: "Любой наш канал", subscription: "Подписка", api: "API", record: "Запись или кэш" };
const READ_FILTERS = Object.keys(READ_FILTER_LABEL) as ReadFilter[];

/** Колонка «Чтение» (Z177-n78): что было с чтением листа — подпись, подсказка и вид метки. Данные: `trial_jobs.read_source` (Z195-Э2) и `read_calls` (сумма, переходы на API).
 *  Источник не записан и вызовов нет — «не записано»: старые задания и воркер /try честно, без выдумок. */
export type ReadKind = "subscription" | "api" | "mixed" | "record" | "cache" | "unknown";
export type ReadCell = { kind: ReadKind; label: string; hint: string };
export const usdText = (x: number): string => x.toFixed(2).replace(".", ",");
export function readCell(source: string | null, usd: number | null, transitions: number, accounts: string[] = []): ReadCell {
  const sum = usd !== null && usd > 0 ? ` · ${usdText(usd)} долл.` : "";
  const nehvatilo = transitions > 0 ? "Подписки не хватило — часть чтения ушла на платное API." : "";
  const sub = accounts.length ? `Подписка · учётка ${accounts.join(", ")}` : "Подписка";     // какая из наших подписок Claude читала (имя из rules/uchetki.json)
  if (source === "record") return { kind: "record", label: "Запись", hint: "Настоящего чтения не было: повтор записи стенда." };
  if (source === "cache") return { kind: "cache", label: "Кэш", hint: "Настоящего чтения не было: тот же лист взят из кэша." };
  if (source === "api" || source === "api_home_down") {
    return { kind: "api", label: `API${sum}`, hint: source === "api_home_down" ? "Дом не отвечал — чтение ушло на платное API." : nehvatilo || "Чтение через платное API (шлюз Vercel)." };
  }
  if (source === "subscription") {
    if (usd !== null && usd > 0) return { kind: "mixed", label: `${sub} + API${sum}`, hint: nehvatilo || "Основное чтение по подписке, часть — платное API." };
    return { kind: "subscription", label: sub, hint: "Бесплатное чтение по подписке Claude." };
  }
  return { kind: "unknown", label: "не записано", hint: "Задание шло до учёта чтения — источник не записан." };
}

export type UploadsQuery = {
  q: string;
  status: UploadStatus | "all";
  /** all — все; none — свободная проба /try без партнёра; иначе id партнёра. */
  partner: string;
  act: "all" | "yes" | "no";
  /** Z177-n78: чтение листа — подписка / платное API / запись. */
  read: ReadFilter;
  period: Period;
  page: number;
};

export const DEFAULT_QUERY: UploadsQuery = { q: "", status: "all", partner: "all", act: "all", read: "all", period: "all", page: 1 };

/** Адрес запроса → фильтры; незнакомое значение — по умолчанию (в базу ничего чужого не уходит). */
export function parseQuery(sp: URLSearchParams): UploadsQuery {
  const status = sp.get("status") ?? "all";
  const act = sp.get("act") ?? "all";
  const read = sp.get("read") ?? "all";
  const period = sp.get("period") ?? DEFAULT_QUERY.period;
  const partner = (sp.get("partner") ?? "all").slice(0, 60);
  const page = Number(sp.get("page"));
  return {
    q: (sp.get("q") ?? "").trim().slice(0, 40),
    status: (STATUSES as string[]).includes(status) ? (status as UploadStatus) : "all",
    partner: partner || "all",
    act: act === "yes" || act === "no" ? act : "all",
    read: (READ_FILTERS as string[]).includes(read) ? (read as ReadFilter) : "all",
    period: (PERIODS as string[]).includes(period) ? (period as Period) : DEFAULT_QUERY.period,
    page: Number.isInteger(page) && page >= 1 && page <= 100000 ? page : 1,
  };
}

/** Фильтры → адрес запроса (то, что равно умолчанию, не пишем). */
export function toParams(q: UploadsQuery, withPage = true): URLSearchParams {
  const sp = new URLSearchParams();
  if (q.q) sp.set("q", q.q);
  if (q.status !== "all") sp.set("status", q.status);
  if (q.partner !== "all") sp.set("partner", q.partner);
  if (q.act !== "all") sp.set("act", q.act);
  if (q.read !== "all") sp.set("read", q.read);
  if (q.period !== DEFAULT_QUERY.period) sp.set("period", q.period);
  if (withPage && q.page > 1) sp.set("page", String(q.page));
  return sp;
}

/** Есть ли что-то, кроме значений по умолчанию (для «Ничего не найдено» и «Сбросить»). */
export const isFiltered = (q: UploadsQuery): boolean => toParams(q, false).size > 0;

/** Номер загрузки на экране — первые 6 знаков публичного ключа (кадр 5); полный нужен только в карточке. */
export const shortId = (id: string): string => id.slice(0, 6);

export { fmtDateTime } from "@/lib/admin/dates";

/** Из User-Agent — «Chrome 131 · Windows». Не узнали — «Другой браузер»; пусто — null (прочерк). */
export function browserLabel(ua: string | null | undefined): string | null {
  const s = (ua ?? "").trim();
  if (!s) return null;
  const pick = (re: RegExp): string | null => re.exec(s)?.[1]?.split(".")[0] ?? null;
  let name: string;
  let ver: string | null;
  if ((ver = pick(/(?:Edg|EdgA|EdgiOS)\/([\d.]+)/))) name = "Edge";
  else if ((ver = pick(/OPR\/([\d.]+)/))) name = "Opera";
  else if ((ver = pick(/(?:Firefox|FxiOS)\/([\d.]+)/))) name = "Firefox";
  else if ((ver = pick(/(?:Chrome|CriOS)\/([\d.]+)/))) name = "Chrome";
  else if (/Safari\//.test(s)) {
    name = "Safari";
    ver = pick(/Version\/([\d.]+)/);
  } else return "Другой браузер";
  const os = /iPhone/.test(s) ? "iPhone" : /iPad/.test(s) ? "iPad" : /Android/.test(s) ? "Android" : /Windows/.test(s) ? "Windows" : /Macintosh|Mac OS X/.test(s) ? "Mac" : /CrOS/.test(s) ? "ChromeOS" : /Linux/.test(s) ? "Linux" : null;
  return [ver ? `${name} ${ver}` : name, os].filter(Boolean).join(" · ");
}

/** Ячейка CSV для Excel: текст, который начинается с = + - @, Excel принимает за формулу — User-Agent приходит от чужого браузера, поэтому ставим апостроф. */
export function csvCell(v: string | number | null | undefined): string {
  let s = v === null || v === undefined ? "" : String(v);
  if (/^[=+\-@\t\r]/.test(s)) s = `'${s}`;
  return /[;"\r\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

/** Строки → CSV с разделителем «;» и меткой UTF-8: Excel открывает русский текст без мастера импорта. */
export const toCsv = (head: string[], body: (string | number | null)[][]): string =>
  "\ufeff" + [head, ...body].map((r) => r.map(csvCell).join(";")).join("\r\n") + "\r\n";

/** Адрес тура задания для «Скопировать адрес тура» (Z177-n81, TG 692): `<адрес сайта>/try/<номер>/tour` — без ключей, кук и параметров. Адрес сайта — как в письмах и API (`lib/http/origin.ts:tourOrigin`). */
export const tourAddress = (origin: string, id: string): string => `${origin.replace(/\/$/, "")}/try/${encodeURIComponent(id)}/tour`;
