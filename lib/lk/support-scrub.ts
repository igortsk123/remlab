// Вырезка секретов из отчёта партнёра в поддержку (Z177-q20, шаг Р2): сервер собирает запись ЗАНОВО из того, что прислала страница, и режет сам — браузеру не верим.
// Чистая логика, без базы: `lib/lk/support-report.ts` сохраняет результат. Секрет заменяется на «[скрыто]»; общие правила ключей и заголовков — из `lib/trial/trace-scrub.ts`.
// Что вырезаем: заголовки авторизации и куки; поля по имени (key, token, secret, password, code, signature, authorization, webhookSecret…); боевые ключи `rl_live_…`/`rl_test_…`;
// `?k=`/`token=`/`sig=` в адресах; любую длинную «кашу» из 24+ знаков (кроме uuid); телефоны вида «+7 …». Файлы в отчёт не попадают: тела больше 2 КБ режутся с пометкой.

import { scrubText } from "@/lib/trial/trace-scrub";

export const HIDDEN = "[скрыто]";
export const TEXT_MAX = 2048;          // ответ и тело запроса
export const NOTE_MAX = 500;           // приписка партнёра
export const UA_MAX = 200;
export const STAGES_MAX = 20;
export const REPORT_MAX_BYTES = 8192;  // готовая запись (после вырезки)

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const SECRET_NAME = /(?:key|token|secret|password|authorization|cookie|signature)$/;
const SECRET_EXACT = new Set(["code", "sig", "k", "phone", "phones", "telefon", "tel"]);

/** Имя поля или заголовка — секретное? Регистр, «-» и «_» не важны (apiKey = api_key = Api-Key). */
export function secretName(name: string): boolean {
  const n = name.toLowerCase().replace(/[-_\s]/g, "");
  return SECRET_EXACT.has(n) || SECRET_NAME.test(n);
}

const URL_PARAM = /([?&](?:k|t|token|sig|key|api[_-]?key|apikey|code|secret|link)=)[^&\s"'<>]+/gi;
const OWN_KEY = /\brl_(?:live|test)_[A-Za-z0-9_-]{6,}/g;
const PHONE = /\+\d[\d\s().-]{8,}\d/g;
const LONG = /[A-Za-z0-9_-]{24,}/g;

/** Текст без секретов (длину не режет). */
export function maskText(t: string): string {
  let s = scrubText(t) ?? "";
  s = s.replace(OWN_KEY, HIDDEN).replace(URL_PARAM, `$1${HIDDEN}`).replace(PHONE, HIDDEN);
  return s.replace(LONG, (m) => (UUID.test(m) ? m : HIDDEN));
}

/** Режет до `max` знаков с пометкой, сколько убрано. */
export function cut(s: string, max: number): string {
  return s.length > max ? `${s.slice(0, max)}…[обрезано ${s.length - max}]` : s;
}

/** Любое значение (объект тела, массив) без секретов: секретные поля — «[скрыто]», строки — через `maskText`; глубина ≤ 6, массивы и объекты ≤ 50 элементов. */
export function maskValue(v: unknown, depth = 0): unknown {
  if (typeof v === "string") return maskText(v);
  if (v === null || typeof v === "number" || typeof v === "boolean") return v;
  if (depth >= 6 || typeof v !== "object") return v === undefined ? null : "[вложено слишком глубоко]";
  if (Array.isArray(v)) return v.slice(0, 50).map((x) => maskValue(x, depth + 1));
  const out: Record<string, unknown> = {};
  for (const [k, x] of Object.entries(v as Record<string, unknown>).slice(0, 50)) out[k.slice(0, 60)] = secretName(k) ? HIDDEN : maskValue(x, depth + 1);
  return out;
}

/** Текст тела/ответа: строка или значение → строка без секретов, ≤ `max` знаков. */
export function textOf(v: unknown, max = TEXT_MAX): string | null {
  if (v === undefined || v === null || v === "") return null;
  const s = typeof v === "string" ? maskText(v) : JSON.stringify(maskValue(v));
  return cut(s, max);
}

export type Stage = { name: string; ms: number | null; ok: boolean | null };
export type ReportIn = {
  reportId: string; method: string; path: string; status: number;
  requestBody?: unknown; responseText?: unknown; stages?: unknown; build?: unknown; ua?: unknown; note?: unknown;
};
export type ReportBody = {
  v: 1; call: { method: string; path: string }; status: number; request: string | null; response: string | null; stages: Stage[];
  build: string; ua: string | null; note: string | null;
};

const METHODS = new Set(["GET", "POST", "PUT", "PATCH", "DELETE"]);
export const UUID_LOWER = /^[0-9a-f-]{36}$/;

/** Проверка входа: возвращает готовый вид или код ошибки (`bad_report_id`, `bad_method`, `bad_path`, `bad_status`). */
export function parseReport(raw: unknown): { ok: true; r: ReportIn } | { ok: false; error: string } {
  const b = raw && typeof raw === "object" && !Array.isArray(raw) ? (raw as Record<string, unknown>) : {};
  const reportId = typeof b.reportId === "string" ? b.reportId.toLowerCase() : "";
  if (!UUID_LOWER.test(reportId) || !UUID.test(reportId)) return { ok: false, error: "bad_report_id" };
  const method = typeof b.method === "string" ? b.method.toUpperCase() : "";
  if (!METHODS.has(method)) return { ok: false, error: "bad_method" };
  const path = typeof b.path === "string" ? b.path : "";
  if (!path.startsWith("/") || path.length > 300) return { ok: false, error: "bad_path" };
  const status = b.status;
  if (typeof status !== "number" || !Number.isInteger(status) || status < 0 || status > 599) return { ok: false, error: "bad_status" };   // 0 — ответа не было (сеть, таймаут)
  return { ok: true, r: { reportId, method, path, status, requestBody: b.requestBody, responseText: b.responseText, stages: b.stages, build: b.build, ua: b.ua, note: b.note } };
}

function stagesOf(v: unknown, max = STAGES_MAX): Stage[] {
  if (!Array.isArray(v)) return [];
  return v.slice(0, max).flatMap((s): Stage[] => {
    if (!s || typeof s !== "object") return [];
    const o = s as Record<string, unknown>;
    const name = typeof o.name === "string" ? cut(maskText(o.name), 60) : "";
    if (!name) return [];
    return [{ name, ms: typeof o.ms === "number" && Number.isFinite(o.ms) ? Math.round(o.ms) : null, ok: typeof o.ok === "boolean" ? o.ok : null }];
  });
}

const str = (v: unknown, max: number): string | null => (typeof v === "string" && v.trim() ? cut(maskText(v.trim()), max) : null);

/** Запись для базы из прихода страницы: всё вырезано, длины ограничены; `build` — версия СБОРКИ СЕРВЕРА (страница её не диктует). */
export function buildBody(r: ReportIn, build: string, shrink = 0): ReportBody {
  const k = shrink ? 4 : 1;
  return {
    v: 1, call: { method: r.method, path: cut(maskText(r.path), 300) }, status: r.status,
    request: textOf(r.requestBody, TEXT_MAX / k), response: textOf(r.responseText, TEXT_MAX / k),
    stages: stagesOf(r.stages, shrink ? 10 : STAGES_MAX), build: cut(maskText(build), 60) || "unknown",
    ua: str(r.ua, UA_MAX), note: str(r.note, NOTE_MAX),
  };
}

/** Запись, влезающая в 8 КБ: сперва обычная, потом ужатая (ответ и тело ÷4, этапов ≤ 10); не влезла — null (ручка ответит 413 `too_big`). */
export function fitBody(r: ReportIn, build: string): { body: ReportBody; size: number } | null {
  for (const shrink of [0, 1]) {
    const body = buildBody(r, build, shrink);
    const size = Buffer.byteLength(JSON.stringify(body), "utf8");
    if (size <= REPORT_MAX_BYTES) return { body, size };
  }
  return null;
}
