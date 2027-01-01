// Z4066 (план Астры №099, О7 «Партнёрский API и консоль»): расписание опроса статуса планировки в консоли «Проверка API» — ЧИСТАЯ логика, без React, часов и сети.
// Экран каждый раз спрашивает эту функцию «что дальше?» и получает одно из двух: подождать столько-то и спросить, или больше не спрашивать (и почему).
// Правила:
//  • после конечного статуса (ready, failed, expired) запросов больше нет — задание уже не изменится;
//  • нажал «Остановить» — запросов нет; «Спросить сейчас» экран делает сам, минуя расписание, и дальше опрашивает по нему же;
//  • не дольше POLL_MAX_MS с начала опроса — потом «Перестали спрашивать: прошло N минут» (текст `stage.polling.stopped`, число — `minutesStopped`);
//  • не чаще одного раза в POLL_INTERVAL_MS на планировку — так сказано в документации (`docs/partner-api-v1/README.md`: «не чаще раза в 30 секунд»);
//  • скрытая вкладка опрос не учащает: пауза между запросами там не короче, чем на видимой, — на самом деле длиннее (POLL_HIDDEN_MS);
//  • если сервер ответил 429/503 с `Retry-After`, ждём не меньше этого (но не дольше POLL_RETRY_MAX_MS, чтобы опрос не ушёл «в сутки»).
// Допущения, которых нет в документах словами (числа выбраны здесь, пересмотреть по слову директора/Астры): POLL_MAX_MS = 30 минут («быстрый режим укладывается в
// полчаса»; в режиме «за сутки» человек жмёт «Спросить сейчас»), POLL_HIDDEN_MS = 2 минуты, POLL_RETRY_MAX_MS = 5 минут. Соседний файл ленты (№098, `api-proverka-lenta.ts`)
// сюда не подключён: он ещё не в main, а конечность статуса берётся прямо из контракта `partnerPlanStatus`.

import { partnerPlanStatus, type PartnerPlanStatus } from "@/contracts/partner-api";

export const POLL_INTERVAL_MS = 30_000;
export const POLL_HIDDEN_MS = 120_000;
export const POLL_MAX_MS = 30 * 60_000;
export const POLL_RETRY_MAX_MS = 5 * 60_000;

/** Статусы, после которых задание не меняется: запросы прекращаются. Остальные (queued, running) — идёт. */
export const FINAL_STATUSES: readonly PartnerPlanStatus[] = ["ready", "failed", "expired"];
/** Статусы, пока которых опрос нужен. */
export const ACTIVE_STATUSES: readonly PartnerPlanStatus[] = ["queued", "running"];

export const isFinalStatus = (s: PartnerPlanStatus): boolean => FINAL_STATUSES.includes(s);

export type PollState = {
  /** Последний известный статус; `null` — ещё ни разу не спрашивали. */
  status: PartnerPlanStatus | null;
  /** Вкладка сейчас скрыта (`document.visibilityState === "hidden"`). */
  hidden: boolean;
  /** Сколько мс прошло с начала опроса. */
  sinceStartMs: number;
  /** Сколько мс прошло с последнего запроса; `null` — запросов ещё не было. */
  sinceLastAskMs: number | null;
  /** Человек нажал «Остановить». */
  stoppedByUser: boolean;
  /** Сервер просил подождать (`Retry-After`), мс; `null` — не просил. */
  retryAfterMs?: number | null;
};

export type PollDecision =
  | { kind: "ask"; afterMs: number }
  | { kind: "stop"; reason: "final" | "user" | "timeout"; /** Для текста «прошло N минут»; только при `timeout`. */ minutesStopped?: number };

const nonNeg = (x: number): number => (Number.isFinite(x) && x > 0 ? x : 0);

/** Что делать дальше: спросить через `afterMs` или прекратить. Порядок причин: «Остановить» → конечный статус → предел времени. */
export function nextPoll(s: PollState): PollDecision {
  if (s.stoppedByUser) return { kind: "stop", reason: "user" };
  if (s.status !== null && isFinalStatus(s.status)) return { kind: "stop", reason: "final" };
  if (nonNeg(s.sinceStartMs) >= POLL_MAX_MS) return { kind: "stop", reason: "timeout", minutesStopped: Math.round(POLL_MAX_MS / 60_000) };
  if (s.sinceLastAskMs === null) return { kind: "ask", afterMs: 0 };              // первый запрос — сразу
  const pause = s.hidden ? POLL_HIDDEN_MS : POLL_INTERVAL_MS;
  const left = Math.max(0, pause - nonNeg(s.sinceLastAskMs));
  const retry = Math.min(POLL_RETRY_MAX_MS, nonNeg(s.retryAfterMs ?? 0));
  return { kind: "ask", afterMs: Math.max(left, retry) };
}

/** Подпись для `stage.polling`: «каждые {n} с» — по видимой вкладке. */
export const pollEverySeconds = (): number => POLL_INTERVAL_MS / 1000;

/** Сверка с контрактом: каждый статус контракта — либо конечный, либо активный; новый статус без решения тест покажет. */
export const statusesUnclassified = (): string[] =>
  partnerPlanStatus.options.filter((s) => !FINAL_STATUSES.includes(s) && !ACTIVE_STATUSES.includes(s));
