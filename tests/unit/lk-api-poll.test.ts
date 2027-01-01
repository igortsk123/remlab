import { describe, expect, it } from "vitest";
import { partnerPlanStatus } from "@/contracts/partner-api";
import {
  ACTIVE_STATUSES,
  FINAL_STATUSES,
  POLL_HIDDEN_MS,
  POLL_INTERVAL_MS,
  POLL_MAX_MS,
  POLL_RETRY_MAX_MS,
  isFinalStatus,
  nextPoll,
  pollEverySeconds,
  statusesUnclassified,
  type PollState,
} from "@/lib/lk/api-proverka-poll";

// Z4066 (план Астры №099): расписание опроса консоли «Проверка API». Главное: после конечного статуса запросов больше нет, скрытая вкладка опрос не учащает.
// Числа в ожидании записаны руками (30 с — «не чаще раза в 30 секунд» из docs/partner-api-v1/README.md; 2 мин, 30 мин, 5 мин — допущения файла), не взяты у проверяемой функции.

const S = (o: Partial<PollState> = {}): PollState => ({ status: "running", hidden: false, sinceStartMs: 60_000, sinceLastAskMs: 10_000, stoppedByUser: false, ...o });

describe("расписание опроса: константы", () => {
  it("интервал 30 с (документация), скрытая вкладка 2 мин, предел 30 мин, потолок ожидания по Retry-After 5 мин", () => {
    expect(POLL_INTERVAL_MS).toBe(30_000);
    expect(POLL_HIDDEN_MS).toBe(120_000);
    expect(POLL_MAX_MS).toBe(1_800_000);
    expect(POLL_RETRY_MAX_MS).toBe(300_000);
    expect(pollEverySeconds()).toBe(30);
  });

  it("все статусы контракта разобраны: конечные — ready, failed, expired; идущие — queued, running; лишнего нет", () => {
    expect([...FINAL_STATUSES]).toEqual(["ready", "failed", "expired"]);
    expect([...ACTIVE_STATUSES]).toEqual(["queued", "running"]);
    expect(statusesUnclassified()).toEqual([]);
    expect([...partnerPlanStatus.options].sort()).toEqual(["expired", "failed", "queued", "ready", "running"]);
  });
});

describe("после завершения запросы прекращаются", () => {
  it.each(["ready", "failed", "expired"] as const)("статус %s — больше не спрашиваем, на любой вкладке и в любое время", (status) => {
    expect(isFinalStatus(status)).toBe(true);
    for (const hidden of [false, true]) for (const sinceLastAskMs of [null, 0, 29_999, 30_000, 10 * 60_000]) {
      expect(nextPoll(S({ status, hidden, sinceLastAskMs }))).toEqual({ kind: "stop", reason: "final" });
    }
  });

  it.each(["queued", "running"] as const)("статус %s — спрашиваем дальше", (status) => {
    expect(isFinalStatus(status)).toBe(false);
    expect(nextPoll(S({ status }))).toEqual({ kind: "ask", afterMs: 20_000 });
  });

  it("результат пришёл между запросами: как только статус стал готов, следующий запрос отменён", () => {
    expect(nextPoll(S({ status: "running", sinceLastAskMs: 29_000 }))).toEqual({ kind: "ask", afterMs: 1_000 });
    expect(nextPoll(S({ status: "ready", sinceLastAskMs: 29_000 }))).toEqual({ kind: "stop", reason: "final" });
  });
});

describe("интервал и первый запрос", () => {
  it("первый запрос — сразу, даже на скрытой вкладке", () => {
    expect(nextPoll(S({ status: null, sinceLastAskMs: null, sinceStartMs: 0 }))).toEqual({ kind: "ask", afterMs: 0 });
    expect(nextPoll(S({ status: null, sinceLastAskMs: null, sinceStartMs: 0, hidden: true }))).toEqual({ kind: "ask", afterMs: 0 });
  });

  it("на видимой вкладке — не чаще раза в 30 с: ждём остаток до 30 с", () => {
    expect(nextPoll(S({ sinceLastAskMs: 0 }))).toEqual({ kind: "ask", afterMs: 30_000 });
    expect(nextPoll(S({ sinceLastAskMs: 12_000 }))).toEqual({ kind: "ask", afterMs: 18_000 });
    expect(nextPoll(S({ sinceLastAskMs: 30_000 }))).toEqual({ kind: "ask", afterMs: 0 });
    expect(nextPoll(S({ sinceLastAskMs: 45_000 }))).toEqual({ kind: "ask", afterMs: 0 });
  });

  it("часы ушли назад или мусор вместо числа — не ждём «минус» и не «навсегда»", () => {
    expect(nextPoll(S({ sinceLastAskMs: -5_000 }))).toEqual({ kind: "ask", afterMs: 30_000 });
    expect(nextPoll(S({ sinceLastAskMs: Number.NaN }))).toEqual({ kind: "ask", afterMs: 30_000 });
  });
});

describe("скрытая вкладка не учащает опрос", () => {
  it("на скрытой вкладке пауза 2 мин вместо 30 с", () => {
    expect(nextPoll(S({ hidden: true, sinceLastAskMs: 0 }))).toEqual({ kind: "ask", afterMs: 120_000 });
    expect(nextPoll(S({ hidden: true, sinceLastAskMs: 100_000 }))).toEqual({ kind: "ask", afterMs: 20_000 });
    expect(nextPoll(S({ hidden: true, sinceLastAskMs: 120_000 }))).toEqual({ kind: "ask", afterMs: 0 });
  });

  it("при любом времени с прошлого запроса скрытая вкладка ждёт не меньше видимой", () => {
    for (const sinceLastAskMs of [0, 1, 1_000, 15_000, 29_999, 30_000, 60_000, 119_999, 120_000, 500_000]) {
      const visible = nextPoll(S({ hidden: false, sinceLastAskMs }));
      const hidden = nextPoll(S({ hidden: true, sinceLastAskMs }));
      expect(visible.kind).toBe("ask");
      expect(hidden.kind).toBe("ask");
      if (visible.kind === "ask" && hidden.kind === "ask") expect(hidden.afterMs, `прошло ${sinceLastAskMs} мс`).toBeGreaterThanOrEqual(visible.afterMs);
    }
  });

  it("вкладку снова открыли: следующий запрос не позже, чем по видимому расписанию (прошло 100 с — спросить сразу)", () => {
    expect(nextPoll(S({ hidden: true, sinceLastAskMs: 100_000 }))).toEqual({ kind: "ask", afterMs: 20_000 });
    expect(nextPoll(S({ hidden: false, sinceLastAskMs: 100_000 }))).toEqual({ kind: "ask", afterMs: 0 });
  });
});

describe("остановка человеком и предел времени", () => {
  it("«Остановить» — запросов нет, на любом статусе и вкладке; причина «user»", () => {
    for (const status of [null, "queued", "running"] as const) for (const hidden of [false, true]) {
      expect(nextPoll(S({ status, hidden, stoppedByUser: true }))).toEqual({ kind: "stop", reason: "user" });
    }
  });

  it("«Остановить» сильнее конечного статуса: причина не подменяется", () => {
    expect(nextPoll(S({ status: "ready", stoppedByUser: true }))).toEqual({ kind: "stop", reason: "user" });
  });

  it("через 30 минут с начала опроса — «перестали спрашивать: прошло 30 минут»; за миллисекунду до — ещё спрашиваем", () => {
    expect(nextPoll(S({ sinceStartMs: 1_799_999, sinceLastAskMs: 30_000 }))).toEqual({ kind: "ask", afterMs: 0 });
    expect(nextPoll(S({ sinceStartMs: 1_800_000 }))).toEqual({ kind: "stop", reason: "timeout", minutesStopped: 30 });
    expect(nextPoll(S({ sinceStartMs: 3_600_000, hidden: true }))).toEqual({ kind: "stop", reason: "timeout", minutesStopped: 30 });
  });

  it("конечный статус важнее предела: по готовой планировке не пишем «перестали спрашивать»", () => {
    expect(nextPoll(S({ status: "ready", sinceStartMs: 3_600_000 }))).toEqual({ kind: "stop", reason: "final" });
  });
});

describe("сервер просил подождать (Retry-After)", () => {
  it("ждём не меньше, чем просили: 60 с вместо оставшихся 20", () => {
    expect(nextPoll(S({ sinceLastAskMs: 10_000, retryAfterMs: 60_000 }))).toEqual({ kind: "ask", afterMs: 60_000 });
  });

  it("просили меньше остатка интервала — остаётся интервал", () => {
    expect(nextPoll(S({ sinceLastAskMs: 10_000, retryAfterMs: 5_000 }))).toEqual({ kind: "ask", afterMs: 20_000 });
  });

  it("просили на сутки — ждём не больше 5 минут (иначе опрос «пропадает»)", () => {
    expect(nextPoll(S({ retryAfterMs: 86_400_000 }))).toEqual({ kind: "ask", afterMs: 300_000 });
  });

  it("мусор или минус в Retry-After не ломает расписание", () => {
    expect(nextPoll(S({ sinceLastAskMs: 10_000, retryAfterMs: -1 }))).toEqual({ kind: "ask", afterMs: 20_000 });
    expect(nextPoll(S({ sinceLastAskMs: 10_000, retryAfterMs: Number.NaN }))).toEqual({ kind: "ask", afterMs: 20_000 });
    expect(nextPoll(S({ sinceLastAskMs: 10_000, retryAfterMs: null }))).toEqual({ kind: "ask", afterMs: 20_000 });
  });
});
