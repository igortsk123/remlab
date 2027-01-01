// Общий порядок этапов задания — от приёма планировки до готового тура и фотографий (план Астры №1011, раздел «Связь с конвейером», задача Z4080).
// Один словарь для кабинета: какие этапы бывают, в каком порядке, какие можно пропустить и куда можно перейти дальше. Чистые данные и функции: без базы, сети, времени.
// Откуда слова: `contracts/trial.ts` (`trialStage` — этапы чтения планировки), «Обустроить» (мебель), публикация версии тура (`bundleVersion`), фото комнат (`contracts/trial-foto.ts`).
// Кабинет только показывает этап и отправляет разрешённые команды; размеры, стиль и приём моделей определяют другие направления — здесь их нет.
// Как именно конкретное задание превращается в этап (по статусу, мебели, версии тура, фото) — задача 1016 (`lib/lk/plan-progress.ts`); здесь только порядок и правила переходов.

import { z } from "zod";
import type { TrialStage } from "@/contracts/trial";

/** Этапы по порядку, как идёт задание. Порядок массива — и есть порядок этапов. */
export const PLAN_STAGE_IDS = ["accepted", "queued", "reading", "furnishing", "tour", "photos", "ready"] as const;
export const planStageId = z.enum(PLAN_STAGE_IDS);
export type PlanStageId = z.infer<typeof planStageId>;

/** Что видит человек: коротко и простыми словами. */
export const PLAN_STAGE_LABEL: Readonly<Record<PlanStageId, string>> = {
  accepted: "Принято",
  queued: "Ждёт очереди",
  reading: "Читаем планировку",
  furnishing: "Подбираем и расставляем мебель",
  tour: "Собираем 3D-тур",
  photos: "Готовим фотографии комнат",
  ready: "Готово",
};

/** Этапы, которых у задания может не быть: без мебели (чтение «etazhi», нет подходящих моделей) и без фотографий комнат. Остальные этапы обязательны. */
export const PLAN_STAGES_SKIPPABLE: readonly PlanStageId[] = ["furnishing", "photos"];

/** Номер этапа в порядке (с нуля). */
export function planStageIndex(id: PlanStageId): number {
  return PLAN_STAGE_IDS.indexOf(id);
}

/** Последний этап: после него перехода нет. */
export function isPlanFinal(id: PlanStageId): boolean {
  return planStageIndex(id) === PLAN_STAGE_IDS.length - 1;
}

/** Куда можно перейти от этапа: на следующий и, если он необязательный, — через него дальше (всегда только вперёд, по порядку). */
export function planNextStages(id: PlanStageId): PlanStageId[] {
  const out: PlanStageId[] = [];
  for (let i = planStageIndex(id) + 1; i < PLAN_STAGE_IDS.length; i++) {
    const next = PLAN_STAGE_IDS[i]!;
    out.push(next);
    if (!PLAN_STAGES_SKIPPABLE.includes(next)) break;
  }
  return out;
}

/** Можно ли перейти с этапа `from` на этап `to`: только вперёд, обязательный этап не перескочить, на себя и назад нельзя. */
export function canPlanAdvance(from: PlanStageId, to: PlanStageId): boolean {
  return planNextStages(from).includes(to);
}

/** Этапы чтения планировки (`trialStage`) → общий этап. Второй проход «проверяю / рисую заново» (`verify`, `redraw`) и сохранение (`export`) — всё ещё чтение.
 *  `done` у чтения — планировка прочитана, это ещё не «готово» задания: общий этап определяют мебель, версия тура и фотографии (1016), поэтому здесь `null`. */
export const TRIAL_STAGE_PLAN: Readonly<Record<TrialStage, PlanStageId | null>> = {
  queued: "queued",
  raster: "reading",
  labels: "reading",
  walls: "reading",
  repair: "reading",
  verify: "reading",
  redraw: "reading",
  export: "reading",
  done: null,
};
