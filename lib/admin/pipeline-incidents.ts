// Инциденты конвейера каталога (план Астры №1009, «Связь с конвейером», Z4164): инцидент связан с ТОВАРОМ, ПРИЧИНОЙ, ОТВЕТСТВЕННЫМ и РЕЗУЛЬТАТОМ РАЗБОРА.
// Инцидент — это полоса неудач одного этапа одного товара: открывается первой неудачей (`failed`/`refused`, событие №1002) и закрывается первым выполненным
// шагом того же этапа («починилось само») либо записью «разобрано» от человека. Повторные неудачи внутри полосы новый инцидент не заводят; неудача после
// выполненного шага — новый инцидент с новым номером. Чистые функции: без базы, сети, часов и денег; где хранятся записи разбора — отдельная задача
// (таблицы под это пока нет, миграцию эта задача не трогает). Кабинет только показывает и записывает действия человека; размеры, стиль и приём моделей
// определяют другие направления (№2, №5, №7). Зависимости: события — `contracts/catalog-pipeline-event.ts` (№1002), история — `lib/admin/pipeline-history.ts` (№1005),
// передача на разбор — команда `review` из `contracts/pipeline-command.ts` (№1007), коды причин — `contracts/catalog-pipeline.ts` (№1001).
// Поправка владельца TG 2000: деньги по инцидентам не считаются — ни поля расхода, ни баланса здесь нет; расход решает только законченная планировка.
import { z } from "zod";
import { parseProductId, parseReasonCode, type ReasonCode } from "@/contracts/catalog-pipeline";
import type { PipelineEvent, PipelineEventSource } from "@/contracts/catalog-pipeline-event";
import type { PipelineCommandInput } from "@/contracts/pipeline-command";
import { buildPipelineHistory, type PipelineAttempt } from "@/lib/admin/pipeline-history";

// ── Состояния и результаты разбора ───────────────────────────────────────────

/** open — есть неудача, никто не взял и не передал на разбор; in_review — передан на разбор или взят ответственным; resolved — закрыт. */
export const INCIDENT_STATES = ["open", "in_review", "resolved"] as const;
export type IncidentState = (typeof INCIDENT_STATES)[number];

export const INCIDENT_STATE_TITLES: Readonly<Record<IncidentState, string>> = {
  open: "открыт",
  in_review: "на разборе",
  resolved: "закрыт",
};

/** Что решил человек: исправлено / не дефект / не чиним. Четвёртый исход, `recovered`, ставит сам код, когда этап потом выполнился. */
export const RESOLVE_OUTCOMES = ["fixed", "not_an_issue", "wont_fix"] as const;
export type ResolveOutcome = (typeof RESOLVE_OUTCOMES)[number];
export type IncidentOutcome = ResolveOutcome | "recovered";

export const OUTCOME_TITLES: Readonly<Record<IncidentOutcome, string>> = {
  fixed: "исправлено",
  not_an_issue: "не дефект",
  wont_fix: "не чиним",
  recovered: "этап потом выполнился",
};

/** Исходы, без объяснения которых закрытие бесполезно для журнала («не дефект» и «не чиним» — решение, его надо объяснить). */
export const OUTCOMES_WITH_NOTE: readonly ResolveOutcome[] = ["not_an_issue", "wont_fix"];

// ── Запись человека о разборе ────────────────────────────────────────────────

const ISO_WITH_ZONE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?(Z|[+-]\d{2}:\d{2})$/;
const isoMoment = z.string().regex(ISO_WITH_ZONE, "время: ISO 8601 с часовым поясом").refine((s) => !Number.isNaN(Date.parse(s)), "время не существует");

/** Действие человека над инцидентом: `take` — взял в работу (становится ответственным), `resolve` — закрыл с результатом разбора. */
export const incidentRecord = z
  .object({
    recordId: z.string().min(1).max(64),
    incidentId: z.string().min(1).max(200),
    at: isoMoment,
    /** Кто сделал (маска телефона владельца или имя роли); пустое не бывает: ответственный без имени — не ответственный. */
    by: z.string().trim().min(1).max(64),
    kind: z.enum(["take", "resolve"]),
    outcome: z.enum(RESOLVE_OUTCOMES).nullable(),
    note: z.string().trim().min(1).max(300).nullable(),
  })
  .strict()
  .superRefine((r, ctx) => {
    if (r.kind === "take" && r.outcome !== null) ctx.addIssue({ code: "custom", path: ["outcome"], message: "у «взял в работу» результата разбора нет" });
    if (r.kind === "resolve" && r.outcome === null) ctx.addIssue({ code: "custom", path: ["outcome"], message: "при закрытии результат разбора обязателен" });
    if (r.outcome !== null && OUTCOMES_WITH_NOTE.includes(r.outcome) && r.note === null) {
      ctx.addIssue({ code: "custom", path: ["note"], message: "у «не дефект» и «не чиним» пояснение обязательно" });
    }
  });
export type IncidentRecord = z.infer<typeof incidentRecord>;

export function parseIncidentRecord(input: unknown): IncidentRecord {
  return incidentRecord.parse(input);
}

/** Передача на разбор: команда `review` владельца (№1007) с временем и автором; другие команды инцидентов не касаются. */
export type ReviewHandoff = Pick<PipelineCommandInput, "commandId" | "objectId" | "stage" | "command" | "reason"> & { at: string; by: string };

// ── Инцидент ─────────────────────────────────────────────────────────────────

export type Incident = {
  /** `<товар>|<этап>|<номер первого события неудачи>`: не меняется, пока полоса не закрыта и не началась новая. */
  incidentId: string;
  /** Товар (`<mid>_<внешний номер>`, как в №1001) или другой объект конвейера. */
  objectId: string;
  /** Магазин из номера товара; `null` — номер не вида `<mid>_<внешний>`. */
  mid: number | null;
  stage: string;
  /** Причина открытия — причина первой неудачи полосы (как записал источник). */
  reason: string;
  reasonCode: ReasonCode;
  /** Причина последней неудачи (может отличаться от первой). */
  lastReason: string;
  /** Сколько неудачных попыток в полосе. */
  failedAttempts: number;
  opened: { at: string; eventId: string; source: PipelineEventSource; version: number; result: "failed" | "refused" };
  state: IncidentState;
  /** Ответственный — тот, кто последним «взял в работу»; `null` — никто не взял (у закрытого без разбора человеком тоже `null`). */
  owner: { by: string; at: string } | null;
  /** Передача на разбор из команды `review`; `null` — не передавали. */
  handoff: { commandId: string; by: string; at: string; reason: string } | null;
  /** Результат разбора; `null` — инцидент не закрыт. */
  resolution: { outcome: IncidentOutcome; at: string; by: string | null; note: string | null } | null;
};

export type RejectedItem = { kind: "record" | "handoff"; id: string; code: "unknown_incident" | "before_opening" | "already_resolved" | "not_review"; };

export type IncidentBuild = { incidents: Incident[]; rejected: RejectedItem[] };

export function buildIncidentId(objectId: string, stage: string, firstEventId: string): string {
  return `${objectId}|${stage}|${firstEventId}`;
}

type Episode = { attempts: PipelineAttempt[]; recoveredBy: PipelineAttempt | null };

/** Полосы неудач одного этапа: неудачи подряд до первого выполненного шага; пропущенный шаг (`skipped`) полосу не закрывает. */
function episodesOf(attempts: readonly PipelineAttempt[]): Episode[] {
  const out: Episode[] = [];
  let cur: Episode | null = null;
  for (const a of attempts) {
    if (a.result === "failed" || a.result === "refused") {
      if (!cur) { cur = { attempts: [], recoveredBy: null }; out.push(cur); }
      cur.attempts.push(a);
    } else if (a.result === "ok" && cur) {
      cur.recoveredBy = a;
      cur = null;
    }
  }
  return out;
}

const ms = (s: string): number => Date.parse(s);
const REASON_MISSING = "причина не указана";

/** Собрать инциденты из событий, записей разбора и передач на разбор. Порядок прихода не важен; повторная доставка записи или команды — один раз (первая).
 *  Запись, которую нельзя отнести к инциденту (чужой номер, до открытия, после закрытия), не теряется молча — она в `rejected` с кодом. Вход не меняется. */
export function buildIncidents(events: readonly PipelineEvent[], records: readonly IncidentRecord[] = [], handoffs: readonly ReviewHandoff[] = []): IncidentBuild {
  const objectIds: string[] = [];
  for (const e of events) if (!objectIds.includes(e.objectId)) objectIds.push(e.objectId);

  type Draft = { inc: Incident; openedMs: number; endMs: number | null; recovered: PipelineAttempt | null };
  const drafts: Draft[] = [];
  for (const objectId of objectIds) {
    const h = buildPipelineHistory(objectId, events);
    for (const st of h.stages) {
      for (const ep of episodesOf(st.attempts)) {
        const first = ep.attempts[0]!;
        const last = ep.attempts[ep.attempts.length - 1]!;
        const reason = first.reason ?? REASON_MISSING;
        const inc: Incident = {
          incidentId: buildIncidentId(objectId, st.stage, first.eventId),
          objectId,
          mid: parseProductId(objectId)?.mid ?? null,
          stage: st.stage,
          reason,
          reasonCode: parseReasonCode(reason),
          lastReason: last.reason ?? REASON_MISSING,
          failedAttempts: ep.attempts.length,
          opened: { at: first.at, eventId: first.eventId, source: first.source, version: first.version, result: first.result as "failed" | "refused" },
          state: "open",
          owner: null,
          handoff: null,
          resolution: null,
        };
        drafts.push({ inc, openedMs: ms(first.at), endMs: ep.recoveredBy ? ms(ep.recoveredBy.at) : null, recovered: ep.recoveredBy });
      }
    }
  }

  const rejected: RejectedItem[] = [];
  const byId = new Map(drafts.map((d) => [d.inc.incidentId, d]));

  // Записи разбора: по времени (при равном — по номеру записи), повтор одной записи — один раз.
  const seenRec = new Set<string>();
  const recs = records.filter((r) => (seenRec.has(r.recordId) ? false : (seenRec.add(r.recordId), true)));
  recs.sort((a, b) => ms(a.at) - ms(b.at) || (a.recordId < b.recordId ? -1 : a.recordId > b.recordId ? 1 : 0));
  for (const r of recs) {
    const d = byId.get(r.incidentId);
    if (!d) { rejected.push({ kind: "record", id: r.recordId, code: "unknown_incident" }); continue; }
    if (ms(r.at) < d.openedMs) { rejected.push({ kind: "record", id: r.recordId, code: "before_opening" }); continue; }
    if (d.inc.resolution || (d.endMs !== null && ms(r.at) > d.endMs)) { rejected.push({ kind: "record", id: r.recordId, code: "already_resolved" }); continue; }
    if (r.kind === "take") d.inc.owner = { by: r.by, at: r.at };
    else d.inc.resolution = { outcome: r.outcome as ResolveOutcome, at: r.at, by: r.by, note: r.note };
  }

  // Передачи на разбор: к полосе того же товара и этапа, в её границах.
  const seenCmd = new Set<string>();
  for (const c of handoffs) {
    const key = `${c.objectId}|${c.commandId}`;
    if (seenCmd.has(key)) continue;
    seenCmd.add(key);
    if (c.command !== "review") { rejected.push({ kind: "handoff", id: c.commandId, code: "not_review" }); continue; }
    const t = ms(c.at);
    const d = drafts.find((x) => x.inc.objectId === c.objectId && x.inc.stage === c.stage && t >= x.openedMs && (x.endMs === null || t <= x.endMs));
    if (!d) { rejected.push({ kind: "handoff", id: c.commandId, code: "unknown_incident" }); continue; }
    if (!d.inc.handoff) d.inc.handoff = { commandId: c.commandId, by: c.by, at: c.at, reason: c.reason ?? REASON_MISSING };
  }

  for (const d of drafts) {
    if (!d.inc.resolution && d.recovered) d.inc.resolution = { outcome: "recovered", at: d.recovered.at, by: null, note: null };
    d.inc.state = d.inc.resolution ? "resolved" : d.inc.owner || d.inc.handoff ? "in_review" : "open";
  }
  const incidents = drafts.map((d) => d.inc).sort((a, b) => ms(a.opened.at) - ms(b.opened.at) || (a.incidentId < b.incidentId ? -1 : a.incidentId > b.incidentId ? 1 : 0));
  return { incidents, rejected };
}

/** Инциденты одного товара (все этапы и все полосы), по времени открытия. */
export function incidentsOfProduct(list: readonly Incident[], objectId: string): Incident[] {
  return list.filter((i) => i.objectId === objectId);
}

export type IncidentCounts = { total: number; open: number; in_review: number; resolved: number; /** не закрытых и без ответственного */ unowned: number };

/** Счётчики для шапки списка: итоги сходятся (open + in_review + resolved = total). */
export function incidentCounts(list: readonly Incident[]): IncidentCounts {
  const c: IncidentCounts = { total: list.length, open: 0, in_review: 0, resolved: 0, unowned: 0 };
  for (const i of list) {
    c[i.state]++;
    if (i.state !== "resolved" && i.owner === null) c.unowned++;
  }
  return c;
}
