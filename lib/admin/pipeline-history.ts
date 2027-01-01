// История отдельного товара по событиям конвейера (план Астры №1005, «Связь с конвейером», задача Z4162; читает события №1002 — `contracts/catalog-pipeline-event.ts`).
// Главное правило: повторная попытка НЕ затирает прежнюю — все попытки и все причины остаются в истории; «сейчас» определяет самое позднее событие, а не номер попытки
// (у новой версии товара попытки считаются с 1 заново). Чистые функции: без базы, сети, времени и денег; где события хранятся — другая задача (таблицы нет, миграцию не трогала).
// Кабинет только показывает историю; размеры, стиль и приём моделей определяют другие направления.
import { pipelineEventKey, pipelineEventMs, type PipelineEvent, type PipelineEventResult, type PipelineEventSource } from "@/contracts/catalog-pipeline-event";

/** Одна попытка на этапе — то, что случилось, без пересчётов. */
export type PipelineAttempt = {
  eventId: string;
  source: PipelineEventSource;
  version: number;
  attempt: number;
  at: string;
  result: PipelineEventResult;
  reason: string | null;
};

/** История одного этапа: все попытки по времени, последняя, число неудач и причины каждой неудачи. */
export type PipelineStageHistory = {
  stage: string;
  attempts: PipelineAttempt[];
  /** Самая поздняя попытка — состояние этапа сейчас. */
  last: PipelineAttempt;
  /** Сколько раз этап не удался или был отказан (`failed`/`refused`) за всё время. */
  failures: number;
  /** Причины неудач за всё время, по порядку событий (каждая попытка — своя строка; одинаковые причины разных попыток не склеиваются). */
  reasons: { version: number; attempt: number; at: string; result: "failed" | "refused"; reason: string }[];
  /** Этап сейчас выполнен, хотя раньше не удавался: «починили». */
  recovered: boolean;
};

export type PipelineHistory = {
  objectId: string;
  /** Этапы в порядке первого появления во времени. */
  stages: PipelineStageHistory[];
  /** Этап самого позднего события — где товар сейчас. `null` — событий нет. */
  current: string | null;
  /** Сколько разных событий вошло в историю. */
  events: number;
  /** Сколько повторных доставок одного и того же события отброшено (первое сохраняется). */
  duplicates: number;
};

const byMoment = (a: PipelineEvent, b: PipelineEvent): number =>
  pipelineEventMs(a) - pipelineEventMs(b) || a.version - b.version || a.attempt - b.attempt || (a.eventId < b.eventId ? -1 : a.eventId > b.eventId ? 1 : 0);

const toAttempt = (e: PipelineEvent): PipelineAttempt =>
  ({ eventId: e.eventId, source: e.source, version: e.version, attempt: e.attempt, at: e.at, result: e.result, reason: e.reason });

/** Собрать историю товара `objectId` из событий (порядок прихода не важен; чужие товары пропускаются; повторная доставка того же события — один раз, первая). */
export function buildPipelineHistory(objectId: string, events: readonly PipelineEvent[]): PipelineHistory {
  const seen = new Set<string>();
  const mine: PipelineEvent[] = [];
  let duplicates = 0;
  for (const e of events) {
    if (e.objectId !== objectId) continue;
    const key = pipelineEventKey(e);
    if (seen.has(key)) { duplicates++; continue; }
    seen.add(key);
    mine.push(e);
  }
  mine.sort(byMoment);
  const order: string[] = [];
  const perStage = new Map<string, PipelineEvent[]>();
  for (const e of mine) {
    if (!perStage.has(e.stage)) { order.push(e.stage); perStage.set(e.stage, []); }
    perStage.get(e.stage)!.push(e);
  }
  const stages = order.map((stage): PipelineStageHistory => {
    const list = perStage.get(stage)!;
    const attempts = list.map(toAttempt);
    const last = attempts[attempts.length - 1]!;
    const bad = list.filter((e): e is PipelineEvent & { result: "failed" | "refused"; reason: string } => (e.result === "failed" || e.result === "refused") && e.reason !== null);
    return {
      stage, attempts, last,
      failures: bad.length,
      reasons: bad.map((e) => ({ version: e.version, attempt: e.attempt, at: e.at, result: e.result, reason: e.reason })),
      recovered: last.result === "ok" && bad.length > 0,
    };
  });
  const lastEvent = mine[mine.length - 1];
  return { objectId, stages, current: lastEvent ? lastEvent.stage : null, events: mine.length, duplicates };
}

/** Последняя причина неудачи товара по всем этапам, которая ещё «держит» товар: этап, где сейчас не выполнено/отказано. Нет такого — `null`. */
export function currentPipelineProblem(h: PipelineHistory): { stage: string; result: "failed" | "refused"; reason: string; attempt: number } | null {
  for (let i = h.stages.length - 1; i >= 0; i--) {
    const s = h.stages[i]!;
    if ((s.last.result === "failed" || s.last.result === "refused") && s.last.reason !== null) {
      return { stage: s.stage, result: s.last.result, reason: s.last.reason, attempt: s.last.attempt };
    }
  }
  return null;
}
