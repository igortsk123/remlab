// Правила нажатий «ок»/«брак» на /lab/mesh-check (T-20261112-118). Чистые функции: их гоняет vitest, repo-marks.ts только исполняет.
// «Брак» — та же очередь переделки, что «переделать» на /lab/mesh-audit (решение → мост DEV → инбокс; платный перегон — только
// обычной волной мешей с её потолком). Отметка человека и состояние переделки разные вещи (Codex 12.11): «брак» сохраняется
// всегда, решение создаётся, только если переделка ещё не идёт; повторное нажатие снимает отметку всегда, а решение отменяет,
// пока его не забрала волна (иначе отметка снята, переделка идёт — reason queued_kept, вкладка предупреждает).

import { MAX_MANUAL_REDO, type Verdict } from "./rules";
import type { ReviewState } from "./types";

export type Press = "ok" | "bad";
export type Mark = "ok" | "bad";

export interface MarkState {
  generationKey: string;
  status: string;
  manualAttempts: number;
  mark: string | null;
}

export type PressPlan =
  | { applied: true; log: Mark | "clear"; next: Mark | null; wasBad: boolean; decide?: Verdict; cancel?: true; reason?: "release_requested" }
  | { applied: false; reason: "stale" | "state_conflict"; message: string };

const CANCELLABLE = new Set(["redo_requested", "replace_needed"]); // как rules.checkCancel: в волну ещё не ушло
const ACTIVE_REWORK = new Set(["redo_requested", "redo_queued", "replace_needed"]); // решение уже есть, второго не нужно

/** Снятие «брака»: отменить решение, если можно; ушло в волну — отметку снимаем сразу, а отмену ставим в очередь к конвейеру (`release_requested`:
 *  он откатит переделку, если новая модель ещё не готова, и подтвердит ACK `cancelled`; не успел — ACK `too_late`, переделка остаётся). */
function unBad(item: MarkState): { cancel?: true; reason?: "release_requested" } {
  if (CANCELLABLE.has(item.status)) return { cancel: true };
  if (item.status === "redo_queued") return { reason: "release_requested" };
  return {};
}

/** expected — какую отметку видела вкладка (null — «не проверено»): другая вкладка успела нажать раньше — не применяем молча. */
export function planPress(item: MarkState, generationKey: string, press: Press, expected: Mark | null): PressPlan {
  if (item.generationKey !== generationKey) return { applied: false, reason: "stale", message: "модель уже заменена, обновите страницу" };
  if ((item.mark ?? null) !== expected) return { applied: false, reason: "state_conflict", message: "отметку уже поменяли в другой вкладке" };

  if (press === item.mark) {
    return { applied: true, log: "clear", next: null, wasBad: false, ...(press === "bad" ? unBad(item) : {}) };
  }
  if (press === "bad") {
    if (ACTIVE_REWORK.has(item.status)) return { applied: true, log: "bad", next: "bad", wasBad: true };
    const decide: Verdict = item.manualAttempts < MAX_MANUAL_REDO ? "redo" : "replace_needed";
    return { applied: true, log: "bad", next: "bad", wasBad: true, decide };
  }
  return { applied: true, log: "ok", next: "ok", wasBad: item.mark === "bad", ...(item.mark === "bad" ? unBad(item) : {}) };
}

const BRAK_STATUSES = new Set(["redo_requested", "redo_queued", "redo_blocked"]);

/** Итог владельца по ТЕКУЩЕМУ мешу — одна функция для сервера и кабинета (проект a5w2 Z259 §1). Новое поколение сбрасывает всё в «ждёт проверки» (отметка и статус карточки сбрасываются).
 *  Идёт переделка — «брак» даже при отметке «ок» (снятие брака в очереди ещё не подтверждено конвейером: правда — то, что реально происходит).
 *  Переделки кончились (`replace_needed`: третье «Брак») — «замена»: отдельная плашка «Ожидает замены», модель на DEV отвязывается (Z177-n99, a8 п.3). */
export function ownerStatus(item: { status: string; mark: string | null; markWasBad: boolean }): ReviewState {
  if (item.status === "replace_needed") return "zamena";
  if (BRAK_STATUSES.has(item.status) || item.mark === "bad") return "brak";
  if (item.mark === "ok") return item.markWasBad ? "ne_brak" : "proveren";
  return "ozhidaet";
}

/** «Проверено» = есть отметка по текущему поколению (сбрасывается новым поколением). */
export function isChecked(item: { mark: string | null }): boolean {
  return item.mark === "ok" || item.mark === "bad";
}

export function checkStateLine(item: {
  status: string;
  manualAttempts: number;
  mark: string | null;
  redoneAt: string | null;
  reworkError: string | null;
}): { text: string; tone: "bad" | "info" } | null {
  const n = `${item.manualAttempts} из ${MAX_MANUAL_REDO}`;
  switch (item.status) {
    case "redo_requested":
      return { text: `брак · уйдёт на переделку ${n}`, tone: "bad" };
    case "redo_queued":
      return { text: `на переделке ${n}`, tone: "bad" };
    case "redo_blocked":
      return { text: `переделка не удалась: ${item.reworkError ?? "см. конвейер"}`, tone: "bad" };
    case "replace_needed":
      return { text: "нужна замена товара или фото", tone: "bad" };
  }
  if (item.redoneAt && !item.mark) return { text: `сделана заново (${n}), посмотрите ещё раз`, tone: "info" };
  return null;
}
