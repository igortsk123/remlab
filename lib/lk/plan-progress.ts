// Понятное состояние задания для кабинета (план Астры №1016, «Связь с конвейером»): из уже существующих полей задания (статус, этап чтения, журнал этапов)
// и признаков мебели, тура и фотографий получаем ОДИН общий этап (`contracts/plan-pipeline.ts`), слова для человека и время ожидания. Кабинет только показывает.
// Чистая функция: без базы, сети и часов — текущее время приходит аргументом. Размеры, стиль и приём моделей здесь не определяются.
// Допущения (сверить с Астрой): «Принято» — задание только создано и журнал этапов пуст; ошибка, отмена и срок — исходы, а не этапы: показываем этап, на котором остановилось.

import { trialStage, trialStatus, type TrialStage, type TrialStatus } from "@/contracts/trial";
import { PLAN_STAGE_IDS, PLAN_STAGE_LABEL, PLAN_STAGES_SKIPPABLE, TRIAL_STAGE_PLAN, planStageIndex, type PlanStageId } from "@/contracts/plan-pipeline";

/** Есть ли у задания этап: `none` — его у задания нет (без мебели, без фотографий), `pending` — ждёт или идёт, `done` — сделан. */
export type PlanPart = "none" | "pending" | "done";

export type PlanProgressInput = {
  status: TrialStatus;
  stage: TrialStage;
  /** Журнал этапов чтения: когда вошли в каждый. Может быть пустым (задание только принято). */
  stages: readonly { stage: TrialStage; at: string }[];
  createdAt: string;
  furniture: PlanPart;
  /** Версия тура опубликована. */
  tourPublished: boolean;
  photos: PlanPart;
};

/** После скольких минут в одном этапе показываем «задерживается» (этап «Готово» не ждёт). */
export const PLAN_DELAY_MINUTES: Readonly<Record<Exclude<PlanStageId, "ready">, number>> = { accepted: 5, queued: 15, reading: 10, furnishing: 20, tour: 15, photos: 15 };

export type PlanOutcome = "running" | "waiting" | "done" | "failed" | "cancelled" | "expired";
export type PlanStepState = "done" | "now" | "next" | "skipped";

export type PlanProgress = {
  stage: PlanStageId;
  label: string;
  /** Планировка закончена (чтение прошло): от тура, мебели и фотографий не зависит — «Планировка готова» показываем, даже когда 3D ещё собирается или сборка сломалась (поправка владельца TG 2000). */
  planningDone: boolean;
  outcome: PlanOutcome;
  /** Что сказать человеку одной строкой. */
  text: string;
  /** Сколько минут задание в текущем этапе; `null` — задание закончено (готово, ошибка, отмена, срок) и ожидания нет. */
  waitMinutes: number | null;
  /** Ждёт дольше обычного для этого этапа. Закончено — всегда `false`. */
  delayed: boolean;
  steps: { id: PlanStageId; label: string; state: PlanStepState }[];
};

const OUTCOME_TEXT: Record<Exclude<PlanOutcome, "running" | "waiting">, string> = {
  done: "Готово",
  failed: "Не получилось на этапе",
  cancelled: "Отменено на этапе",
  expired: "Срок вышел на этапе",
};

/** Слова, когда планировка уже закончена: она не пропадает от того, что дальше (3D, мебель, фото) что-то остановилось. */
export const PLANNING_DONE_TEXT = "Планировка готова";
const OUTCOME_AFTER_PLANNING: Record<"failed" | "cancelled" | "expired", string> = {
  failed: "дальше не получилось — чиним",
  cancelled: "дальше отменено",
  expired: "дальше срок вышел",
};

function ms(iso: string, what: string): number {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) throw new RangeError(`${what} «${iso}» не дата`);
  return t;
}

/** Общий этап задания по его полям. Мебель и фотографии, которых у задания нет, перескакиваются; читает не «готово», пока нет тура и фотографий. */
export function planStageOf(input: PlanProgressInput): PlanStageId {
  const stage = trialStage.parse(input.stage);
  const status = trialStatus.parse(input.status);
  if (status === "queued") return input.stages.length === 0 ? "accepted" : "queued";
  const reading = TRIAL_STAGE_PLAN[stage];
  if (reading !== null && status !== "done") return reading;
  // чтение закончено (status done или этап done): дальше — мебель, тур, фотографии
  if (input.furniture === "pending") return "furnishing";
  if (!input.tourPublished) return "tour";
  if (input.photos === "pending") return "photos";
  return "ready";
}

export function planProgress(input: PlanProgressInput, now: Date): PlanProgress {
  const status = trialStatus.parse(input.status);
  const stage = planStageOf(input);
  const idx = planStageIndex(stage);
  const finished = status === "failed" || status === "cancelled" || status === "expired" || stage === "ready";
  const outcome: PlanOutcome = status === "failed" || status === "cancelled" || status === "expired" ? status : stage === "ready" ? "done" : stage === "accepted" || stage === "queued" ? "waiting" : "running";
  // когда вошли в текущий этап: последняя запись журнала, иначе создание
  const last = input.stages.length > 0 ? input.stages.reduce((a, b) => (ms(b.at, "время этапа") >= ms(a.at, "время этапа") ? b : a)) : null;
  const since = ms(last ? last.at : input.createdAt, last ? "время этапа" : "время создания");
  const waitMinutes = finished ? null : Math.max(0, Math.floor((now.getTime() - since) / 60_000));
  const delayed = waitMinutes !== null && stage !== "ready" && waitMinutes > PLAN_DELAY_MINUTES[stage];
  const skipped = (id: PlanStageId): boolean => PLAN_STAGES_SKIPPABLE.includes(id) && (id === "furnishing" ? input.furniture === "none" : input.photos === "none");
  const steps = PLAN_STAGE_IDS.map((id, i) => ({
    id,
    label: PLAN_STAGE_LABEL[id],
    state: (i < idx ? (skipped(id) ? "skipped" : "done") : i === idx ? (outcome === "done" ? "done" : "now") : skipped(id) ? "skipped" : "next") as PlanStepState,
  }));
  const label = PLAN_STAGE_LABEL[stage];
  const planningDone = idx >= planStageIndex("furnishing");
  const text =
    outcome === "done"
      ? OUTCOME_TEXT.done
      : outcome === "running" || outcome === "waiting"
        ? planningDone
          ? `${PLANNING_DONE_TEXT} — ${label.charAt(0).toLowerCase()}${label.slice(1)}`
          : label
        : planningDone
          ? `${PLANNING_DONE_TEXT}, но ${OUTCOME_AFTER_PLANNING[outcome]}`
          : `${OUTCOME_TEXT[outcome]}: ${label}`;
  return { stage, label, planningDone, outcome, text, waitMinutes, delayed, steps };
}
