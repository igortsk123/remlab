// «Где моя планировка» в кабинете (план Астры №1019, раздел «Связь с конвейером»; поправка владельца TG 2000, §2.7: состояние «Тур обновлён» и переход к изменениям).
// ЛОГИКА, не вид: что показать и когда — чистая функция `progressView`; компонент только рисует её ответ. Этапы и слова берём из `lib/lk/plan-progress.ts` (1016) — здесь их не придумываем.
// Кабинет ничего не считает про размеры, стиль и приём моделей и не отправляет команд: только показывает этап, задержку, готовые комнаты и ведёт по ссылкам, которые дали ему данные задания.
// Чистая функция: без базы, сети и часов — текущее время приходит аргументом.

import { planProgress, type PlanProgress as PlanProgressState, type PlanProgressInput } from "@/lib/lk/plan-progress";
import { fmtCreated } from "@/lib/lk/dates";

/** Что кабинету известно про ход задания: поля для `planProgress` (этап, журнал, мебель, тур, фото) и то, чего в них нет. Все добавки — необязательные: нет данных — нет и строки. */
export type PlanPipeline = PlanProgressInput & {
  /** Комнаты планировки: `total` — сколько их, `ready` — у скольких уже есть готовый вид (мебель и фото). Нет или `total` < 1 — строку про комнаты не показываем. */
  rooms?: { ready: number; total: number } | null;
  /** Когда тур последний раз обновили после первой публикации (автозамена товара, правка агента, пересборка комнаты). Нет — тур не обновлялся. */
  tourUpdatedAt?: string | null;
  /** Куда вести «Открыть результат» (тур). Нет — ссылки нет, даже когда тур опубликован. */
  resultHref?: string | null;
  /** Куда вести «Посмотреть изменения» (что именно поменялось в туре). Нет — ссылки нет, состояние «Тур обновлён» остаётся. */
  changesHref?: string | null;
};

export type PlanLink = { href: string; label: string };

export type PlanProgressView = {
  /** Одна строка: где задание (слова из `planProgress`). */
  headline: string;
  outcome: PlanProgressState["outcome"];
  stage: PlanProgressState["stage"];
  planningDone: boolean;
  /** «Задерживается …» — только пока задание не закончено и ждёт дольше обычного для этапа; иначе `null`. */
  delay: string | null;
  /** «Готово комнат: 2 из 5»; `null` — комнат нет в данных. */
  rooms: string | null;
  /** «Тур обновлён 01.01.2027 …» — только когда тур уже опубликован и есть дата обновления; иначе `null`. */
  updated: string | null;
  /** «Открыть результат» — только когда тур опубликован и дана ссылка. */
  result: PlanLink | null;
  /** «Посмотреть изменения» — только вместе с «Тур обновлён» и когда дана ссылка. */
  changes: PlanLink | null;
  steps: PlanProgressState["steps"];
};

/** Только путь внутри кабинета: с «/», но не «//host» и не «/\host» (браузер читает их как чужой сайт). */
const okHref = (h: string | null | undefined): h is string => typeof h === "string" && h.startsWith("/") && !/^\/[\\/]/.test(h);

/** Слова про задержку: сколько минут уже в этом этапе (для этапа «Принято» и «Ждёт очереди» — в ожидании). */
export function delayText(minutes: number, label: string): string {
  return `Задерживается: уже ${minutes} мин — ${label.charAt(0).toLowerCase()}${label.slice(1)}`;
}

/** Комнаты: сколько готово. Неверные числа (дробные, отрицательные, готово больше, чем всего) — не показываем, а не подгоняем. */
export function roomsText(rooms: PlanPipeline["rooms"]): string | null {
  if (!rooms) return null;
  const { ready, total } = rooms;
  if (!Number.isInteger(ready) || !Number.isInteger(total) || total < 1 || ready < 0 || ready > total) return null;
  return `Готово комнат: ${ready} из ${total}`;
}

/** Что показать по заданию. Все правила «когда что видно» — здесь, в одном месте. */
export function progressView(p: PlanPipeline, now: Date): PlanProgressView {
  const s = planProgress(p, now);
  const updatedAtOk = p.tourUpdatedAt != null && Number.isFinite(Date.parse(p.tourUpdatedAt));
  // «Тур обновлён» — тур уже опубликован; до первой публикации обновлять нечего
  const updated = p.tourPublished && updatedAtOk ? `Тур обновлён ${fmtCreated(p.tourUpdatedAt as string)}` : null;
  return {
    headline: s.text,
    outcome: s.outcome,
    stage: s.stage,
    planningDone: s.planningDone,
    delay: s.delayed && s.waitMinutes !== null ? delayText(s.waitMinutes, s.label) : null,
    rooms: roomsText(p.rooms),
    updated,
    result: p.tourPublished && okHref(p.resultHref) ? { href: p.resultHref, label: "Открыть результат" } : null,
    changes: updated !== null && okHref(p.changesHref) ? { href: p.changesHref, label: "Посмотреть изменения" } : null,
    steps: s.steps,
  };
}

const STEP_MARK: Record<PlanProgressState["steps"][number]["state"], string> = { done: "✓", now: "●", next: "○", skipped: "—" };

export function PlanProgress({ pipeline, now }: { pipeline: PlanPipeline; now: Date }) {
  const v = progressView(pipeline, now);
  return (
    <div className="flex flex-col gap-1.5 text-sm" data-testid="plan-progress" data-stage={v.stage} data-outcome={v.outcome} data-planning-done={v.planningDone ? "1" : "0"}>
      <p className="font-semibold text-primary" data-testid="plan-progress-headline">{v.headline}</p>
      {v.delay && <p role="status" className="text-warning-primary" data-testid="plan-progress-delay">{v.delay}</p>}
      {v.rooms && <p className="text-secondary" data-testid="plan-progress-rooms">{v.rooms}</p>}
      {v.updated && <p className="text-secondary" data-testid="plan-progress-updated">{v.updated}</p>}
      <ol className="flex !list-none flex-wrap gap-x-3 gap-y-0.5 text-xs text-tertiary" aria-label="Этапы задания" data-testid="plan-progress-steps">
        {v.steps.map((st) => (
          <li key={st.id} data-state={st.state} aria-current={st.state === "now" ? "step" : undefined} className={st.state === "now" ? "font-semibold text-primary" : undefined}>
            <span aria-hidden>{STEP_MARK[st.state]} </span>
            {st.label}
          </li>
        ))}
      </ol>
      {(v.result || v.changes) && (
        <p className="flex flex-wrap gap-x-4 gap-y-1">
          {v.result && <a href={v.result.href} className="font-semibold text-brand-secondary underline" data-testid="plan-progress-result">{v.result.label}</a>}
          {v.changes && <a href={v.changes.href} className="font-semibold text-brand-secondary underline" data-testid="plan-progress-changes">{v.changes.label}</a>}
        </p>
      )}
    </div>
  );
}
