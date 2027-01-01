// Z4130 (план Астры №1042, «Связь с конвейером»): порядок событий конвейера «товар → модель → квартира» в кабинете.
// Что гарантирует: повторное и запоздавшее событие НЕ возвращает готовый этап товара или квартиры назад; старое событие не отменяет новое;
// пропущенное событие (этап или попытка) видно; связь «исходный товар → его замена» не теряется. Чистые функции: без базы, без часов, без экрана.
//
// Поправка владельца TG 2000 (01.01 14:25): «законченная планировка», «3D» и «мебель» — РАЗНЫЕ этапы, готовность одного не зависит от другого:
// сбой или повтор 3D не отменяет готовую планировку (этапы хранятся отдельно, `isStageDone`), а автозамена товара — это новый объект, связанный
// с прежним (`linkReplacement`); событие порядка деньги НЕ считает и в расчёт не входит (расход решает `lib/partner-api/settle.ts`).
//
// Порядок решают версия, номер попытки и место этапа (`ranks`), НЕ часы источников: у разных направлений часы расходятся, а доставка идёт как придётся.
// Поэтому итог не зависит от порядка прихода: те же события в любом порядке дают одно состояние (тест перебирает все перестановки).
// Названия и места этапов даёт №1001 (`contracts/catalog-pipeline.ts`); здесь их нет — передаются параметром `ranks` (одно место, второго списка не заводим).
// Равное место = этапы идут параллельно (например, планировка готова и 3D строится).
import { pipelineEventKey, type PipelineEvent } from "@/contracts/catalog-pipeline-event";

/** Место этапа: меньше — раньше. Этапы с равным местом друг друга не ждут. */
export type StageRanks = Readonly<Record<string, number>>;

type Result = PipelineEvent["result"];

/** Что известно об этапе в текущей версии объекта: итог последней принятой попытки. */
export type StageRecord = Readonly<{ attempt: number; result: Result; at: string; eventKey: string }>;

export type ObjectOrderState = Readonly<{
  objectId: string;
  /** Самая новая версия, о которой пришло событие; 0 — событий не было. */
  version: number;
  stages: Readonly<Record<string, StageRecord>>;
  /** Номера попыток, о которых пришли события (по этапу, по возрастанию без повторов) — чтобы найти пропущенную попытку. */
  attempts: Readonly<Record<string, readonly number[]>>;
  /** Ключи уже обработанных событий (по возрастанию): повторная доставка ничего не меняет. */
  keys: readonly string[];
}>;

export type OrderVerdict =
  | "applied" // принято, состояние изменилось
  | "duplicate" // то же событие уже было
  | "stale_version" // событие про старую версию объекта: новую не трогает
  | "stale_attempt" // попытка не новее уже принятой того же рода (готово/не готово)
  | "late_stage" // готовый этап пришёл после более дальнего: записан, «текущий» назад не идёт
  | "no_regress" // «не вышло» после «готово» того же этапа: готовое не отменяется
  | "unknown_stage" // такого этапа нет в `ranks`: не выдумываем
  | "superseded"; // объект заменён другим товаром: его события замену не трогают

export type ApplyResult = Readonly<{ state: ObjectOrderState; verdict: OrderVerdict }>;

/** Исходный товар → его замена. Один исходный — одна замена, цепочки допустимы, кругов нет. */
export type ReplacementLinks = Readonly<Record<string, string>>;

export const isDoneResult = (r: Result): boolean => r === "ok" || r === "skipped";

export function emptyOrderState(objectId: string): ObjectOrderState {
  if (objectId.length === 0) throw new Error("objectId: пусто");
  return { objectId, version: 0, stages: {}, attempts: {}, keys: [] };
}

function insertSorted<T extends string | number>(list: readonly T[], item: T): readonly T[] {
  if (list.includes(item)) return list;
  return [...list, item].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0));
}

export function isStageDone(state: ObjectOrderState, stage: string): boolean {
  const r = state.stages[stage];
  return r !== undefined && isDoneResult(r.result);
}

/** Самый дальний готовый этап (по месту; при равных — по имени, чтобы ответ не зависел от порядка прихода); нет готовых — null. */
export function currentStage(state: ObjectOrderState, ranks: StageRanks): string | null {
  let best: string | null = null;
  for (const stage of Object.keys(state.stages).sort()) {
    const rank = ranks[stage];
    if (rank === undefined || !isStageDone(state, stage)) continue;
    if (best === null || rank > (ranks[best] ?? -Infinity)) best = stage;
  }
  return best;
}

/** Применить одно событие. Вход не меняется, возвращается новое состояние и вердикт. */
export function applyEvent(state: ObjectOrderState, e: PipelineEvent, ranks: StageRanks, links: ReplacementLinks = {}): ApplyResult {
  if (e.objectId !== state.objectId) throw new Error(`событие про ${e.objectId}, а состояние про ${state.objectId}`);
  if (isSuperseded(links, e.objectId)) return { state, verdict: "superseded" };
  if (ranks[e.stage] === undefined) return { state, verdict: "unknown_stage" };
  const key = pipelineEventKey(e);
  if (state.keys.includes(key)) return { state, verdict: "duplicate" };
  const keys = insertSorted(state.keys, key);
  if (e.version < state.version) return { state: { ...state, keys }, verdict: "stale_version" };

  // новая версия объекта начинает этапы заново; события прежней версии после этого — stale_version
  const base: ObjectOrderState = e.version > state.version ? { ...emptyOrderState(state.objectId), version: e.version } : state;
  const attempts = { ...base.attempts, [e.stage]: insertSorted(base.attempts[e.stage] ?? [], e.attempt) };
  const settle = (stages: ObjectOrderState["stages"], verdict: OrderVerdict): ApplyResult => ({ state: { ...base, stages, attempts, keys }, verdict });

  const done = isDoneResult(e.result);
  const prev = base.stages[e.stage];
  if (prev) {
    const prevDone = isDoneResult(prev.result);
    if (prevDone && !done) return settle(base.stages, "no_regress");
    if (prevDone === done && e.attempt <= prev.attempt) return settle(base.stages, "stale_attempt");
  }
  const stages = { ...base.stages, [e.stage]: { attempt: e.attempt, result: e.result, at: e.at, eventKey: key } };
  const before = currentStage(base, ranks);
  const late = done && before !== null && (ranks[e.stage] ?? 0) < (ranks[before] ?? 0);
  return settle(stages, late ? "late_stage" : "applied");
}

export type Gaps = Readonly<{
  /** Этапы раньше самого дальнего готового, по которым нет «готово» (ни «ok», ни «skipped»). */
  missingStages: readonly string[];
  /** Пропущенные номера попыток: пришла попытка 3, а про 2 события не было. */
  missingAttempts: readonly Readonly<{ stage: string; attempt: number }>[];
}>;

/** Что пропущено: события, которых ждали, но нет. Пусто — пропусков нет. */
export function findGaps(state: ObjectOrderState, ranks: StageRanks): Gaps {
  const cur = currentStage(state, ranks);
  const curRank = cur === null ? -Infinity : (ranks[cur] ?? -Infinity);
  const missingStages = Object.keys(ranks)
    .filter((s) => (ranks[s] ?? Infinity) < curRank && !isStageDone(state, s))
    .sort((a, b) => (ranks[a] ?? 0) - (ranks[b] ?? 0) || (a < b ? -1 : 1));
  const missingAttempts: { stage: string; attempt: number }[] = [];
  for (const stage of Object.keys(state.attempts).sort()) {
    const seen = state.attempts[stage] ?? [];
    const max = seen.length ? Math.max(...seen) : 0;
    for (let n = 1; n < max; n++) if (!seen.includes(n)) missingAttempts.push({ stage, attempt: n });
  }
  return { missingStages, missingAttempts };
}

// ---- связь «исходный товар → замена» ----

export function isSuperseded(links: ReplacementLinks, objectId: string): boolean {
  return Object.prototype.hasOwnProperty.call(links, objectId);
}

/** Добавить связь. Повтор той же связи ничего не меняет; другая замена для того же исходного, замена самого себя и круг — ошибка. Вход не меняется. */
export function linkReplacement(links: ReplacementLinks, originalId: string, replacementId: string): ReplacementLinks {
  if (originalId.length === 0 || replacementId.length === 0) throw new Error("связь: номер пуст");
  if (originalId === replacementId) throw new Error("товар нельзя заменить самим собой");
  if (isSuperseded(links, originalId)) {
    if (links[originalId] === replacementId) return links;
    throw new Error(`у ${originalId} уже есть замена ${links[originalId]}`);
  }
  if (currentObjectId(links, replacementId) === originalId) throw new Error("круг замен");
  return { ...links, [originalId]: replacementId };
}

/** Действующий товар по цепочке замен: у товара без замены — он сам. */
export function currentObjectId(links: ReplacementLinks, objectId: string): string {
  let id = objectId;
  for (let hops = 0; isSuperseded(links, id); hops++) {
    if (hops > Object.keys(links).length) throw new Error("круг замен");
    id = links[id] as string;
  }
  return id;
}

/** Исходные товары, которые привели к этому: вся цепочка назад (для «история тура: кто кого заменил»). */
export function originalsOf(links: ReplacementLinks, objectId: string): readonly string[] {
  const out: string[] = [];
  let at = objectId;
  for (let guard = 0; guard <= Object.keys(links).length; guard++) {
    const prev = Object.keys(links).find((k) => links[k] === at);
    if (prev === undefined) break;
    out.push(prev);
    at = prev;
  }
  return out;
}

// ---- разбор пачки ----

export type ReplayResult = Readonly<{
  states: Readonly<Record<string, ObjectOrderState>>;
  verdicts: readonly Readonly<{ eventKey: string; verdict: OrderVerdict }>[];
}>;

/** Применить события в том порядке, в каком пришли; состояние на каждый объект. */
export function replayEvents(events: readonly PipelineEvent[], ranks: StageRanks, links: ReplacementLinks = {}): ReplayResult {
  const states: Record<string, ObjectOrderState> = {};
  const verdicts: { eventKey: string; verdict: OrderVerdict }[] = [];
  for (const e of events) {
    const cur = states[e.objectId] ?? emptyOrderState(e.objectId);
    const r = applyEvent(cur, e, ranks, links);
    states[e.objectId] = r.state;
    verdicts.push({ eventKey: pipelineEventKey(e), verdict: r.verdict });
  }
  return { states, verdicts };
}
