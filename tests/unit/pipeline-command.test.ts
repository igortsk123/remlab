// Z4076 (план Астры №1007): команды владельца конвейеру и допустимые переходы (contracts/pipeline-command.ts). Чистые функции, без базы и сети.
import { describe, expect, it } from "vitest";
import { PIPELINE_STAGES } from "@/contracts/catalog-pipeline";
import {
  COMMANDS_WITH_REASON,
  COMMAND_TITLES,
  CONTROL_STATES,
  CONTROL_STATE_TITLES,
  PIPELINE_COMMANDS,
  REFUSAL_CODES,
  REFUSAL_TEXTS,
  TRANSITIONS,
  allowedCommands,
  decideCommand,
  parsePipelineCommand,
  pipelineCommandKey,
  type CommandContext,
  type ControlState,
  type PipelineCommand,
} from "@/contracts/pipeline-command";

const ALL_OK = { sourcesPresent: true, qualityPassed: true } as const;
const ctx = (currentState: ControlState, extra: Partial<CommandContext> = {}): CommandContext => ({ currentState, ...ALL_OK, ...extra });

function cmd(command: PipelineCommand, seenState: ControlState, extra: Record<string, unknown> = {}) {
  return {
    commandId: "c-1",
    objectId: "12_345",
    stage: "gabarity",
    command,
    seenState,
    reason: COMMANDS_WITH_REASON.includes(command) ? "причина" : null,
    ...extra,
  };
}

describe("словари команд и состояний", () => {
  it("четыре команды и семь состояний, у каждого есть подпись", () => {
    expect([...PIPELINE_COMMANDS]).toEqual(["stop", "retry", "continue", "review"]);
    expect(CONTROL_STATES.length).toBe(7);
    for (const c of PIPELINE_COMMANDS) expect(COMMAND_TITLES[c].length).toBeGreaterThan(0);
    for (const s of CONTROL_STATES) expect(CONTROL_STATE_TITLES[s].length).toBeGreaterThan(0);
    for (const r of REFUSAL_CODES) expect(REFUSAL_TEXTS[r].length).toBeGreaterThan(0);
  });
  it("таблица переходов описывает каждое состояние и ведёт только в известные состояния", () => {
    expect(Object.keys(TRANSITIONS).sort()).toEqual([...CONTROL_STATES].sort());
    for (const s of CONTROL_STATES) {
      for (const [c, to] of Object.entries(TRANSITIONS[s])) {
        expect(PIPELINE_COMMANDS).toContain(c);
        expect(CONTROL_STATES).toContain(to);
      }
    }
  });
});

describe("допустимые переходы (что можно показать кнопками)", () => {
  const expected: Record<ControlState, PipelineCommand[]> = {
    not_reached: [],
    waiting: ["stop", "review"],
    running: ["stop", "review"],
    stopped: ["continue", "review"],
    failed: ["retry", "review"],
    done: ["continue"],
    review: [],
  };
  for (const s of CONTROL_STATES) {
    it(`состояние «${s}»`, () => expect(allowedCommands(s)).toEqual(expected[s]));
  }
  it("повторить нельзя, пока работа в очереди или идёт — вторая работа не запускается", () => {
    expect(allowedCommands("waiting")).not.toContain("retry");
    expect(allowedCommands("running")).not.toContain("retry");
  });
  it("на разборе и у не дошедшего команд нет", () => {
    expect(allowedCommands("review")).toEqual([]);
    expect(allowedCommands("not_reached")).toEqual([]);
  });
});

describe("разбор команды", () => {
  it("правильная команда принимается, вход не меняется", () => {
    const input = cmd("stop", "running");
    const copy = JSON.stringify(input);
    expect(parsePipelineCommand(input)).toEqual(input);
    expect(JSON.stringify(input)).toBe(copy);
  });
  it("лишнее поле — ошибка (деньги и права в команду не кладём)", () => {
    expect(() => parsePipelineCommand(cmd("stop", "running", { charged: true }))).toThrow();
    expect(() => parsePipelineCommand(cmd("stop", "running", { role: "owner" }))).toThrow();
  });
  it("остановка и передача на разбор без причины — ошибка; повтор и продолжение причину не требуют", () => {
    expect(() => parsePipelineCommand(cmd("stop", "running", { reason: null }))).toThrow(/причина/);
    expect(() => parsePipelineCommand(cmd("review", "failed", { reason: null }))).toThrow(/причина/);
    expect(() => parsePipelineCommand(cmd("review", "failed", { reason: "  " }))).toThrow();
    expect(parsePipelineCommand(cmd("retry", "failed", { reason: null })).reason).toBeNull();
    expect(parsePipelineCommand(cmd("continue", "stopped", { reason: null })).reason).toBeNull();
  });
  it("неизвестные команда, этап, состояние и пустые номера — ошибка", () => {
    expect(() => parsePipelineCommand(cmd("stop", "running", { command: "delete" }))).toThrow();
    expect(() => parsePipelineCommand(cmd("stop", "running", { stage: "render" }))).toThrow();
    expect(() => parsePipelineCommand(cmd("stop", "running", { seenState: "paused" }))).toThrow();
    expect(() => parsePipelineCommand(cmd("stop", "running", { commandId: "" }))).toThrow();
    expect(() => parsePipelineCommand(cmd("stop", "running", { objectId: "" }))).toThrow();
  });
  it("команду, которой нет в таблице для показанного состояния, не принимаем", () => {
    expect(() => parsePipelineCommand(cmd("retry", "running"))).toThrow(/нельзя/);
    expect(() => parsePipelineCommand(cmd("continue", "review"))).toThrow(/нельзя/);
    expect(() => parsePipelineCommand(cmd("stop", "done"))).toThrow(/нельзя/);
  });
  it("причина длиннее 300 знаков — ошибка, ровно 300 — можно", () => {
    expect(() => parsePipelineCommand(cmd("stop", "running", { reason: "я".repeat(301) }))).toThrow();
    expect(parsePipelineCommand(cmd("stop", "running", { reason: "я".repeat(300) })).reason?.length).toBe(300);
  });
  it("ключ повторной отправки — объект и номер команды", () => {
    expect(pipelineCommandKey({ objectId: "12_345", commandId: "c-1" })).toBe("12_345|c-1");
    expect(pipelineCommandKey({ objectId: "12_346", commandId: "c-1" })).not.toBe(pipelineCommandKey({ objectId: "12_345", commandId: "c-1" }));
  });
});

describe("решение по команде", () => {
  it("остановка: из очереди и из работы — в «остановлен», этап тот же", () => {
    for (const s of ["waiting", "running"] as const) {
      expect(decideCommand({ command: "stop", stage: "gabarity", seenState: s }, ctx(s))).toEqual({ ok: true, to: "stopped", stage: "gabarity" });
    }
  });
  it("остановка не требует ни исходников, ни качества", () => {
    const r = decideCommand({ command: "stop", stage: "model", seenState: "running" }, ctx("running", { sourcesPresent: false, qualityPassed: false }));
    expect(r.ok).toBe(true);
  });
  it("повтор: не прошедший этап идёт в очередь на тот же этап", () => {
    expect(decideCommand({ command: "retry", stage: "stili", seenState: "failed" }, ctx("failed"))).toEqual({ ok: true, to: "waiting", stage: "stili" });
  });
  it("повтор без исходников — отказ «нет исходников»", () => {
    const r = decideCommand({ command: "retry", stage: "stili", seenState: "failed" }, ctx("failed", { sourcesPresent: false }));
    expect(r).toMatchObject({ ok: false, code: "sources_missing" });
  });
  it("повтор при прошедшей проверке качества не требует её: качество нужно только для продвижения", () => {
    expect(decideCommand({ command: "retry", stage: "stili", seenState: "failed" }, ctx("failed", { qualityPassed: false })).ok).toBe(true);
  });
  it("продолжить остановленный: возвращаем в очередь на тот же этап, качество не спрашиваем", () => {
    expect(decideCommand({ command: "continue", stage: "zagruzka", seenState: "stopped" }, ctx("stopped", { qualityPassed: false }))).toEqual({
      ok: true,
      to: "waiting",
      stage: "zagruzka",
    });
  });
  it("продвинуть пройденный этап: очередь на СЛЕДУЮЩИЙ этап", () => {
    for (let i = 0; i < PIPELINE_STAGES.length - 1; i++) {
      const stage = PIPELINE_STAGES[i]!;
      const next = PIPELINE_STAGES[i + 1]!;
      expect(decideCommand({ command: "continue", stage, seenState: "done" }, ctx("done"))).toEqual({ ok: true, to: "waiting", stage: next });
    }
  });
  it("продвинуть с последнего этапа — отказ «дальше некуда», даже когда всё остальное в порядке", () => {
    expect(decideCommand({ command: "continue", stage: "model", seenState: "done" }, ctx("done"))).toMatchObject({ ok: false, code: "no_next_stage" });
  });
  it("продвинуть без исходников — отказ с причиной", () => {
    expect(decideCommand({ command: "continue", stage: "vybor", seenState: "done" }, ctx("done", { sourcesPresent: false }))).toMatchObject({
      ok: false,
      code: "sources_missing",
    });
  });
  it("продвинуть без пройденной проверки качества — отказ с причиной", () => {
    expect(decideCommand({ command: "continue", stage: "vybor", seenState: "done" }, ctx("done", { qualityPassed: false }))).toMatchObject({
      ok: false,
      code: "quality_not_passed",
    });
  });
  it("нет исходников и нет качества одновременно — называем исходники первыми", () => {
    expect(
      decideCommand({ command: "continue", stage: "vybor", seenState: "done" }, ctx("done", { sourcesPresent: false, qualityPassed: false })),
    ).toMatchObject({ code: "sources_missing" });
  });
  it("передача на разбор: из очереди, работы, остановки и неудачи — в «на разборе»", () => {
    for (const s of ["waiting", "running", "stopped", "failed"] as const) {
      expect(decideCommand({ command: "review", stage: "model", seenState: s }, ctx(s))).toEqual({ ok: true, to: "review", stage: "model" });
    }
  });
  it("передача на разбор не требует исходников и качества", () => {
    expect(decideCommand({ command: "review", stage: "model", seenState: "failed" }, ctx("failed", { sourcesPresent: false, qualityPassed: false })).ok).toBe(true);
  });
  it("повтор той же работы: в очереди и в работе — отказ, вторая работа не запускается", () => {
    for (const s of ["waiting", "running"] as const) {
      expect(decideCommand({ command: "retry", stage: "gabarity", seenState: s }, ctx(s))).toMatchObject({ ok: false, code: "not_allowed_from_state" });
    }
  });
  it("устаревший экран: состояние уже другое — отказ, а не исполнение по старой картинке", () => {
    expect(decideCommand({ command: "stop", stage: "gabarity", seenState: "running" }, ctx("done"))).toMatchObject({ ok: false, code: "stale_view" });
    expect(decideCommand({ command: "retry", stage: "gabarity", seenState: "failed" }, ctx("waiting"))).toMatchObject({ ok: false, code: "stale_view" });
  });
  it("устаревший экран важнее любого другого отказа", () => {
    expect(
      decideCommand({ command: "continue", stage: "model", seenState: "done" }, ctx("stopped", { sourcesPresent: false })),
    ).toMatchObject({ code: "stale_view" });
  });
  it("на разборе и у не дошедшего любая команда — отказ по состоянию", () => {
    for (const s of ["review", "not_reached"] as const) {
      for (const c of PIPELINE_COMMANDS) {
        expect(decideCommand({ command: c, stage: "vybor", seenState: s }, ctx(s))).toMatchObject({ ok: false, code: "not_allowed_from_state" });
      }
    }
  });
  it("каждый отказ несёт текст из словаря", () => {
    const r = decideCommand({ command: "retry", stage: "gabarity", seenState: "running" }, ctx("running"));
    expect(r.ok).toBe(false);
    if (!r.ok) expect(r.text).toBe(REFUSAL_TEXTS[r.code]);
  });
  it("решение согласовано с таблицей: всё, что разрешает таблица, при полном наборе условий решается «да», остальное — отказ", () => {
    for (const s of CONTROL_STATES) {
      for (const c of PIPELINE_COMMANDS) {
        const r = decideCommand({ command: c, stage: "vybor", seenState: s }, ctx(s));
        expect(r.ok).toBe(TRANSITIONS[s][c] !== undefined);
      }
    }
  });
});
