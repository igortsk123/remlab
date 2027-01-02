// Показ подбора мебели по комнате: какие модели выбраны и почему отклонены неподходящие (план Астры №1017, «Связь с конвейером», «От планировки до готовой квартиры», задача Z4168).
// Читает запись подбора (`contracts/plan-selection.ts`, №1012 — Z4081) и превращает её в готовый для экрана вид: по каждой комнате и предмету — выбранная модель, версия, размеры, наличие,
// причина выбора; а для отклонённых кандидатов и пустых предметов — причины простыми словами и кому передать исправление (№2 модели, №7 товары, №5 подбор, разработка).
// Кабинет только ПОКАЗЫВАЕТ: подбор не пересчитывается, размеры, стиль и приём моделей определяют другие направления; подбор и замена планировку не списывают (поправка владельца TG 2000).
// Чистые функции: без базы, сети, времени и денег; запись приходит готовой (где она хранится и как читается — другие задачи, таблиц и миграций здесь нет); входную запись не меняют.
import {
  PLAN_CHOICE_REASON_LABEL,
  PLAN_EMPTY_CAUSE_LABEL,
  PLAN_EXCLUSION_STAGE,
  PLAN_SELECTION_STAGES,
  parsePlanSelection,
  planSelectionSummary,
  type PlanCandidate,
  type PlanChoiceReason,
  type PlanEmptyCause,
  type PlanExclusionReason,
  type PlanItem,
  type PlanRoom,
  type PlanSelection,
  type PlanSelectionStage,
  type PlanSelectionSummary,
} from "@/contracts/plan-selection";

/** Что видит человек про причину, по которой кандидата не взяли. Запись по всем причинам контракта: новая причина без слов не соберётся (`Record`). */
export const PLAN_EXCLUSION_REASON_LABEL: Readonly<Record<PlanExclusionReason, string>> = {
  not_accepted: "Модель не принята владельцем",
  not_ready: "Модель ещё не готова",
  unavailable: "Нет в наличии",
  availability_unknown: "Наличие неизвестно",
  other_region: "Товар из другого региона",
  style_mismatch: "Не подошёл стиль",
  size_mismatch: "Не подошли размеры",
  placement_failed: "Не встал при расстановке",
};

/** Кому передать исправление пустого предмета: направление, а не человек (порядок причин — как в контракте). */
export const PLAN_EMPTY_CAUSE_OWNER: Readonly<Record<PlanEmptyCause, string>> = {
  no_model: "Направление №2 (3D-модели)",
  no_product: "Направление №7 (товары)",
  style_mismatch: "Направление №5 (подбор)",
  size_mismatch: "Направление №5 (подбор)",
  processing_error: "Разработка",
};

export type PlanReasonView = { code: PlanExclusionReason; label: string; stage: PlanSelectionStage };

/** Отклонённый кандидат: кто, в каком состоянии и ПОЧЕМУ не взят. Причины — по порядку стадий допуска (модель → товар → стиль → размеры). */
export type PlanExcludedView = {
  productId: string;
  modelVersion: string | null;
  availability: PlanCandidate["availability"];
  footprintText: string | null;
  reasons: PlanReasonView[];
};

/** Выбранная модель предмета: что взяли и почему. */
export type PlanChoiceView = {
  productId: string;
  modelVersion: string;
  availability: PlanCandidate["availability"];
  footprint: { width: number; depth: number; height: number };
  footprintText: string;
  reason: PlanChoiceReason;
  reasonLabel: string;
};

export type PlanEmptyView = {
  cause: PlanEmptyCause;
  label: string;
  /** Кому передать исправление. */
  owner: string;
  /** Предмет не удалось оценить из-за сбоя обработки, а не из-за данных. */
  processingFailed: boolean;
};

export type PlanItemView = {
  role: string;
  outcome: "chosen" | "empty";
  /** Есть у выбранного предмета, иначе `null`. */
  choice: PlanChoiceView | null;
  /** Есть у пустого предмета, иначе `null`. */
  empty: PlanEmptyView | null;
  /** Допущенные, но не выбранные (прошли все стадии), в порядке записи. */
  alsoEligible: string[];
  /** Отклонённые с причинами, в порядке записи. */
  excluded: PlanExcludedView[];
};

export type PlanRoomView = {
  roomId: string;
  style: string | null;
  items: PlanItemView[];
  chosen: number;
  empty: number;
  /** Не выбран НИ ОДИН предмет: комната осталась пустой. */
  isEmptyRoom: boolean;
  /** Сколько кандидатов комнаты отклонено по каждой причине (кандидат с двумя причинами учтён в обеих); нулевые не выводятся. */
  excludedByReason: Partial<Record<PlanExclusionReason, number>>;
  /** Сколько предметов комнаты пусто по каждой причине; нулевые не выводятся. */
  emptyByCause: Partial<Record<PlanEmptyCause, number>>;
};

export type PlanSelectionView = {
  apartmentVersion: number;
  catalogVersion: string;
  rulesVersion: string;
  decidedAt: string;
  rooms: PlanRoomView[];
  summary: PlanSelectionSummary;
};

const STAGE_INDEX = (s: PlanSelectionStage): number => PLAN_SELECTION_STAGES.indexOf(s);

/** «2000 × 900 × 800 мм» — ширина × глубина × высота. */
export function planFootprintText(f: { width: number; depth: number; height: number }): string {
  return `${f.width} × ${f.depth} × ${f.height} мм`;
}

/** Причины кандидата по порядку стадий допуска (при равной стадии — как в записи); так сперва видно самую раннюю поломку. */
function reasonViews(reasons: readonly PlanExclusionReason[]): PlanReasonView[] {
  return reasons
    .map((code, i) => ({ code, label: PLAN_EXCLUSION_REASON_LABEL[code], stage: PLAN_EXCLUSION_STAGE[code], i }))
    .sort((a, b) => STAGE_INDEX(a.stage) - STAGE_INDEX(b.stage) || a.i - b.i)
    .map(({ code, label, stage }) => ({ code, label, stage }));
}

function itemView(it: PlanItem): PlanItemView {
  const chosen = it.outcome === "chosen" ? it.candidates.find((c) => c.decision === "chosen") : undefined;
  const choice: PlanChoiceView | null =
    chosen && chosen.model_version !== null && chosen.footprint_mm !== null && it.choice_reason !== null
      ? {
          productId: chosen.product_id,
          modelVersion: chosen.model_version,
          availability: chosen.availability,
          footprint: { ...chosen.footprint_mm },
          footprintText: planFootprintText(chosen.footprint_mm),
          reason: it.choice_reason,
          reasonLabel: PLAN_CHOICE_REASON_LABEL[it.choice_reason],
        }
      : null;
  const empty: PlanEmptyView | null =
    it.outcome === "empty" && it.empty_cause !== null
      ? { cause: it.empty_cause, label: PLAN_EMPTY_CAUSE_LABEL[it.empty_cause], owner: PLAN_EMPTY_CAUSE_OWNER[it.empty_cause], processingFailed: it.processing_failed }
      : null;
  return {
    role: it.role,
    outcome: it.outcome,
    choice,
    empty,
    alsoEligible: it.candidates.filter((c) => c.decision === "eligible").map((c) => c.product_id),
    excluded: it.candidates
      .filter((c) => c.decision === "excluded")
      .map((c) => ({
        productId: c.product_id,
        modelVersion: c.model_version,
        availability: c.availability,
        footprintText: c.footprint_mm === null ? null : planFootprintText(c.footprint_mm),
        reasons: reasonViews(c.reasons),
      })),
  };
}

/** Вид одной комнаты. */
export function buildPlanRoomView(room: PlanRoom): PlanRoomView {
  const items = room.items.map(itemView);
  const excludedByReason: Partial<Record<PlanExclusionReason, number>> = {};
  const emptyByCause: Partial<Record<PlanEmptyCause, number>> = {};
  let chosen = 0;
  for (const it of items) {
    if (it.outcome === "chosen") chosen++;
    if (it.empty) emptyByCause[it.empty.cause] = (emptyByCause[it.empty.cause] ?? 0) + 1;
    for (const ex of it.excluded) for (const r of ex.reasons) excludedByReason[r.code] = (excludedByReason[r.code] ?? 0) + 1;
  }
  return { roomId: room.room_id, style: room.style, items, chosen, empty: items.length - chosen, isEmptyRoom: chosen === 0, excludedByReason, emptyByCause };
}

/** Вид всего подбора: версии, комнаты в порядке записи, сводка. */
export function buildPlanSelectionView(s: PlanSelection): PlanSelectionView {
  return {
    apartmentVersion: s.apartment_version,
    catalogVersion: s.catalog_version,
    rulesVersion: s.rules_version,
    decidedAt: s.decided_at,
    rooms: s.rooms.map(buildPlanRoomView),
    summary: planSelectionSummary(s),
  };
}

export type PlanSelectionRead = { ok: true; view: PlanSelectionView } | { ok: false; reason: "invalid" };

/** Из любого входа: верная запись — её вид, иначе отказ (кабинет не угадывает и не «дочищает» чужую запись). */
export function readPlanSelectionView(input: unknown): PlanSelectionRead {
  const s = parsePlanSelection(input);
  return s === null ? { ok: false, reason: "invalid" } : { ok: true, view: buildPlanSelectionView(s) };
}

/** По комнате: вид одной комнаты по номеру; такой комнаты в записи нет — `null` (не «первая попавшаяся»). */
export function planRoomViewById(view: Pick<PlanSelectionView, "rooms">, roomId: string): PlanRoomView | null {
  return view.rooms.find((r) => r.roomId === roomId) ?? null;
}
