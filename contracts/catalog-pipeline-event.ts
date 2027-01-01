// Z4159 (план Астры №1002, «Связь с конвейером»): ОДНО общее описание события конвейера «товар → модель → квартира».
// Событие несёт: номер события, источник, номер объекта, версию, попытку, время, этап и НОМЕР ПРЕДЫДУЩЕГО этапа, результат и причину
// (общие требования к событиям, otvet.md § «Общие требования к событиям»). Чистое описание: без базы, без экрана, без денег.
//
// Поправка владельца TG 2000 (01.01 14:25): деньги по событиям НЕ считаются — ни мебель, ни готовность 3D, ни «замена товара» не являются полями
// события; расход решает только законченная планировка в своём месте (`lib/partner-api/settle.ts`). Поэтому описание строгое (`.strict()`):
// поле `charged`, `furniture`, `balance` и подобные — ошибка, а не молча принятое. События аналитики баланс менять не могут.
//
// Названия этапов — от задачи №1001 (`contracts/catalog-pipeline.ts`, Z4070): пока её нет в main, этап — короткое имя из латиницы; когда №1001 влита, сузить
// `pipelineStageName` до её перечисления (одно место). Хозяин файла — №1002; читают №1003 (чтение), №1005 (история), №1009 (инциденты), №1042 (порядок).
import { z } from "zod";

/** Кто прислал событие: три направления конвейера и сам кабинет. */
export const PIPELINE_EVENT_SOURCES = ["n2", "n5", "n7", "cabinet"] as const;

/** Итог шага: выполнен / не выполнен (есть причина) / пропущен (шаг не нужен) / отказано (правило не пустило, есть причина). */
export const PIPELINE_EVENT_RESULTS = ["ok", "failed", "skipped", "refused"] as const;

/** Результаты, при которых причина обязательна: иначе «не вышло» без объяснения. */
export const RESULTS_WITH_REASON: readonly PipelineEventResult[] = ["failed", "refused"];

export const pipelineStageName = z.string().regex(/^[a-z][a-z0-9_]{1,39}$/, "этап: латиница, цифры и «_», 2–40 знаков, с буквы");

/** Дата существует по календарю (31 февраля — нет; сам Date.parse такое «переносит» на март) и время разбирается. */
function isRealMoment(s: string): boolean {
  if (Number.isNaN(Date.parse(s))) return false;
  const y = Number(s.slice(0, 4));
  const m = Number(s.slice(5, 7));
  const d = Number(s.slice(8, 10));
  return new Date(Date.UTC(y, m - 1, d)).getUTCDate() === d && m >= 1 && m <= 12;
}

const ISO_WITH_ZONE = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,3})?(Z|[+-]\d{2}:\d{2})$/;

export const pipelineEvent = z
  .object({
    eventId: z.string().min(1).max(64),
    source: z.enum(PIPELINE_EVENT_SOURCES),
    objectId: z.string().min(1).max(64),
    /** Версия объекта (товара, модели, квартиры), с которой связано событие; с 1. */
    version: z.number().int().min(1).max(1_000_000),
    /** Номер попытки обработки этой версии; с 1. Повторная попытка — новое событие с тем же этапом. */
    attempt: z.number().int().min(1).max(1000),
    /** Когда случилось — время события у источника, с часовым поясом (не время записи в кабинете). */
    at: z.string().regex(ISO_WITH_ZONE, "время: ISO 8601 с часовым поясом").refine(isRealMoment, "время не существует"),
    stage: pipelineStageName,
    /** Этап, который был перед этим; `null` — это первый этап объекта. */
    previousStage: pipelineStageName.nullable(),
    result: z.enum(PIPELINE_EVENT_RESULTS),
    reason: z.string().trim().min(1).max(300).nullable(),
  })
  .strict()
  .superRefine((e, ctx) => {
    if (e.previousStage !== null && e.previousStage === e.stage) {
      ctx.addIssue({ code: "custom", path: ["previousStage"], message: "предыдущий этап не может совпадать с этапом события" });
    }
    if (RESULTS_WITH_REASON.includes(e.result) && e.reason === null) {
      ctx.addIssue({ code: "custom", path: ["reason"], message: "при результате «не выполнено» и «отказано» причина обязательна" });
    }
    if (e.result === "ok" && e.reason !== null) {
      ctx.addIssue({ code: "custom", path: ["reason"], message: "у выполненного шага причины нет" });
    }
  });

export type PipelineEvent = z.infer<typeof pipelineEvent>;
export type PipelineEventResult = (typeof PIPELINE_EVENT_RESULTS)[number];
export type PipelineEventSource = (typeof PIPELINE_EVENT_SOURCES)[number];

/** Разобрать вход: вернёт новое событие или бросит ZodError; вход не меняется. */
export function parsePipelineEvent(input: unknown): PipelineEvent {
  return pipelineEvent.parse(input);
}

/** Ключ повторной доставки: то же событие от того же источника об том же объекте — один результат (при повторе кабинет сохраняет первый). */
export function pipelineEventKey(e: Pick<PipelineEvent, "source" | "objectId" | "eventId">): string {
  return `${e.source}|${e.objectId}|${e.eventId}`;
}

/** Момент события в миллисекундах — для порядка; разные часовые пояса сводятся к одному времени. */
export function pipelineEventMs(e: Pick<PipelineEvent, "at">): number {
  return Date.parse(e.at);
}
