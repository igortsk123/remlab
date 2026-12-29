// Z195-Э2 (Астра § 4 п. 8): единые коды ошибок чтения. Вид ошибки определяют HTTP-код и вид сбоя; слова текста — только запасной путь у подписки (у неё кода нет).
// Таблица одна на TS и Python: `tools/floorplan/rules/read-errors.json` (Python — `tools/floorplan/read_errors.py`); общие случаи — `tests/fixtures/read-errors-cases.json`.
import rules from "@/tools/floorplan/rules/read-errors.json";

export type ReadErrorIn = { via: "api" | "subscription"; status?: number; kind?: string; text?: string };
export type ReadErrorAction = "wait" | "retry" | "final";
export type ReadError = { code: string; action: ReadErrorAction; alarm: string | null; subLimit: boolean; requestSent: boolean };

type Row = { action: ReadErrorAction; alarm: string | null; sub_limit?: boolean; request_sent?: boolean };
const CODES = rules.codes as Record<string, Row>;
const BY_STATUS = rules.by_status as Record<string, string>;
const BY_KIND = rules.by_kind as Record<string, string>;

export const READ_ERROR_CODES: readonly string[] = Object.keys(CODES);

function codeOf(e: ReadErrorIn): string {
  if (e.kind && BY_KIND[e.kind]) return BY_KIND[e.kind]!;
  if (e.via === "api" && typeof e.status === "number") {
    if (BY_STATUS[String(e.status)]) return BY_STATUS[String(e.status)]!;
    if (e.status >= rules.server_from) return "api_server";
  }
  if (e.via === "subscription") {
    const t = (e.text ?? "").toLowerCase();
    if (rules.sub_limit_words.some((w) => t.includes(w))) return "sub_limit";
  }
  return rules.fallback;
}

/** Код, действие (ждать / повторить / окончательно), тревога владельцу, «это лимит подписки» и уходил ли запрос (не ушёл — денег не потрачено). */
export function classifyReadError(e: ReadErrorIn): ReadError {
  const code = codeOf(e);
  const r = CODES[code]!;
  return { code, action: r.action, alarm: r.alarm, subLimit: r.sub_limit === true, requestSent: r.request_sent !== false };
}
