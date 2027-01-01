// Команды владельца конвейеру каталога: остановка, повтор, продолжение, передача на разбор (план Астры №1007, T-20261228-z177/astra-konveyer-0101, § 2).
// Один ответственный за файл (правило плана): здесь ТОЛЬКО описание команды и допустимых переходов; кто вправе отправить (только владелец, №060) и
// как команда хранится и не запускает вторую работу (№1008) — в других задачах. Кабинет показывает и отправляет разрешённые команды; размеры, стиль
// и приём моделей определяют другие направления (№2, №5, №7), не кабинет.
// «Продвинуть» = запросить следующий допустимый этап; без обязательных исходников или без пройденной проверки качества — отказ с причиной (бриф § 2).
// Этапы — из `contracts/catalog-pipeline.ts` (№1001, Z4070), второй номенклатуры нет. Чистые функции: ни базы, ни сети, ни часов.

import { z } from "zod";
import { PIPELINE_STAGES, nextStage, type PipelineStage } from "@/contracts/catalog-pipeline";

// ── Команды ──────────────────────────────────────────────────────────────────

/** Четыре команды владельца: остановить, повторить, продолжить (продвинуть), передать на разбор. */
export const PIPELINE_COMMANDS = ["stop", "retry", "continue", "review"] as const;
export type PipelineCommand = (typeof PIPELINE_COMMANDS)[number];

/** Подписи для кнопок и журнала (по-русски, коротко). */
export const COMMAND_TITLES: Readonly<Record<PipelineCommand, string>> = {
  stop: "Остановить",
  retry: "Повторить",
  continue: "Продолжить",
  review: "Передать на разбор",
};

/** Команды, у которых причина обязательна: остановка и передача на разбор без объяснения бесполезны для журнала. */
export const COMMANDS_WITH_REASON: readonly PipelineCommand[] = ["stop", "review"];

// ── Состояния товара на этапе ────────────────────────────────────────────────

/**
 * Состояние товара на этапе с точки зрения управления:
 * not_reached — до этапа не дошёл; waiting — поставлен в очередь; running — работа идёт; stopped — остановлен владельцем;
 * failed — этап не прошёл; done — этап пройден; review — передан на разбор (решает не кабинет).
 */
export const CONTROL_STATES = ["not_reached", "waiting", "running", "stopped", "failed", "done", "review"] as const;
export type ControlState = (typeof CONTROL_STATES)[number];

export const CONTROL_STATE_TITLES: Readonly<Record<ControlState, string>> = {
  not_reached: "не дошёл",
  waiting: "в очереди",
  running: "в работе",
  stopped: "остановлен",
  failed: "не прошёл",
  done: "прошёл",
  review: "на разборе",
};

/**
 * Допустимые переходы: состояние → команда → новое состояние. Чего в таблице нет, то запрещено.
 * Работа «в работе» не запускается командой: из очереди в работу переводит исполнитель, не кабинет (поэтому повтор ведёт в «в очереди»).
 * Повтор в «в очереди» и «в работе» запрещён — вторая работа по тому же этапу не запускается.
 * Продолжить у пройденного этапа — запросить следующий этап (см. `decideCommand`); у остановленного — вернуть в очередь.
 * На разборе команд нет: результат разбора вносит тот, кто разбирает (задача №1009).
 */
export const TRANSITIONS: Readonly<Record<ControlState, Partial<Record<PipelineCommand, ControlState>>>> = {
  not_reached: {},
  waiting: { stop: "stopped", review: "review" },
  running: { stop: "stopped", review: "review" },
  stopped: { continue: "waiting", review: "review" },
  failed: { retry: "waiting", review: "review" },
  done: { continue: "waiting" },
  review: {},
};

/** Какие команды можно показать кнопками для товара в этом состоянии (порядок — как в `PIPELINE_COMMANDS`). */
export function allowedCommands(state: ControlState): PipelineCommand[] {
  return PIPELINE_COMMANDS.filter((c) => TRANSITIONS[state][c] !== undefined);
}

// ── Сама команда ─────────────────────────────────────────────────────────────

export const pipelineCommand = z
  .object({
    /** Номер команды: по нему повторная отправка той же команды даёт один результат (ключ — `pipelineCommandKey`). */
    commandId: z.string().min(1).max(64),
    /** Товар (номер вида `<mid>_<внешний>`, см. №1001) или другой объект конвейера. */
    objectId: z.string().min(1).max(64),
    stage: z.enum(PIPELINE_STAGES),
    command: z.enum(PIPELINE_COMMANDS),
    /** Состояние, которое владелец видел на экране: если к моменту команды оно другое, команду не исполняем (`stale_view`). */
    seenState: z.enum(CONTROL_STATES),
    reason: z.string().trim().min(1).max(300).nullable(),
  })
  .strict()
  .superRefine((c, ctx) => {
    if (COMMANDS_WITH_REASON.includes(c.command) && c.reason === null) {
      ctx.addIssue({ code: "custom", path: ["reason"], message: "у остановки и передачи на разбор причина обязательна" });
    }
    if (c.seenState && TRANSITIONS[c.seenState][c.command] === undefined) {
      ctx.addIssue({ code: "custom", path: ["command"], message: "эту команду нельзя отправить товару в показанном состоянии" });
    }
  });

export type PipelineCommandInput = z.infer<typeof pipelineCommand>;

/** Разобрать вход: вернёт команду или бросит ZodError; вход не меняется. */
export function parsePipelineCommand(input: unknown): PipelineCommandInput {
  return pipelineCommand.parse(input);
}

/** Ключ повторной отправки: та же команда об том же объекте — один результат (второй работы не запускаем). */
export function pipelineCommandKey(c: Pick<PipelineCommandInput, "objectId" | "commandId">): string {
  return `${c.objectId}|${c.commandId}`;
}

// ── Решение по команде ───────────────────────────────────────────────────────

/** Что известно об объекте к моменту команды — собирает тот, кто исполняет (№1008), не экран. */
export type CommandContext = {
  /** Состояние объекта сейчас (не то, что видел владелец). */
  currentState: ControlState;
  /** Есть все обязательные исходники для этапа (для повтора и продвижения). */
  sourcesPresent: boolean;
  /** Проверка качества пройдена (для продвижения к следующему этапу). */
  qualityPassed: boolean;
};

export const REFUSAL_CODES = [
  "stale_view",
  "not_allowed_from_state",
  "no_next_stage",
  "sources_missing",
  "quality_not_passed",
] as const;
export type RefusalCode = (typeof REFUSAL_CODES)[number];

/** Текст отказа для владельца: по-русски, причина и что делать. */
export const REFUSAL_TEXTS: Readonly<Record<RefusalCode, string>> = {
  stale_view: "Состояние товара уже изменилось. Обновите экран и отправьте команду снова.",
  not_allowed_from_state: "В этом состоянии такую команду отправить нельзя.",
  no_next_stage: "Это последний этап пути, продолжать дальше некуда.",
  sources_missing: "Нет обязательных исходников для этапа — сначала нужно их получить.",
  quality_not_passed: "Проверка качества не пройдена — на следующий этап пока нельзя.",
};

export type CommandDecision =
  | {
      ok: true;
      /** Состояние объекта после команды. */
      to: ControlState;
      /** Этап, к которому относится новое состояние: у «продолжить» пройденного этапа это следующий, у остальных тот же. */
      stage: PipelineStage;
    }
  | { ok: false; code: RefusalCode; text: string };

function refuse(code: RefusalCode): CommandDecision {
  return { ok: false, code, text: REFUSAL_TEXTS[code] };
}

/**
 * Допустима ли команда при текущем состоянии. Порядок проверок: устаревший экран → таблица переходов →
 * продвижение (есть следующий этап, исходники, качество) → повтор (исходники). Вход не меняется.
 */
export function decideCommand(cmd: Pick<PipelineCommandInput, "command" | "stage" | "seenState">, ctx: CommandContext): CommandDecision {
  if (cmd.seenState !== ctx.currentState) return refuse("stale_view");
  const to = TRANSITIONS[ctx.currentState][cmd.command];
  if (to === undefined) return refuse("not_allowed_from_state");

  if (cmd.command === "continue" && ctx.currentState === "done") {
    const next = nextStage(cmd.stage);
    if (next === null) return refuse("no_next_stage");
    if (!ctx.sourcesPresent) return refuse("sources_missing");
    if (!ctx.qualityPassed) return refuse("quality_not_passed");
    return { ok: true, to, stage: next };
  }
  if (cmd.command === "retry" && !ctx.sourcesPresent) return refuse("sources_missing");
  return { ok: true, to, stage: cmd.stage };
}
