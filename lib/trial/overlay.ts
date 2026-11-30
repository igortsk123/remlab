// Вид «Наложение» на странице проверки владельца (T-20261130-nalozhenie-sluzh; владелец 30.11: «наложение вектора на фото, чтобы я глазами видел и давал
// комментарии по наложению — так улучшим OpenCV и проверки вектора»). Лист и наш план — в ОДНОЙ рамке и ОДНОМ масштабе (как «лист слева / план справа»:
// `plan-edit.ts` — `viewBox`, `sheetRect`, `sameSheet`). Чистые функции: решение «показывать ли», подпись отметки, отрезок проёма. Рисует `OverlayCard.tsx`.

import { TRIAL_MARK_COMMENT_MAX, type TrialOwnerPanel, type TrialOwnerPlanView } from "@/contracts/trial";
import { sameSheet } from "@/lib/trial/plan-edit";

/** Комментарий к наложению идёт тем же путём, что «Общий комментарий» (`learn` → trial_owner_marks → журнал владельца, без новой таблицы и миграции);
 *  директор отличает его по началу текста. */
export const OVERLAY_PREFIX = "Наложение: ";
export const OVERLAY_TEXT_MAX = TRIAL_MARK_COMMENT_MAX - OVERLAY_PREFIX.length;
export const OVERLAY_NA = "Наложение недоступно: масштаб примерный (лист показан целиком, рамки совмещения нет).";

/** `wait` — картинку листа ещё не знаем; `ok` — рамка есть и лист той же формы; `na` — рамки нет или лист другой формы (превью PDF, повёрнутый лист). */
export type OverlayState = "wait" | "ok" | "na";
export function overlayState(panel: TrialOwnerPanel | null, size: TrialOwnerPlanView["sheetSize"], nat: { w: number; h: number } | null): OverlayState {
  if (!panel || !panel.sheet || !size || panel.walls.length === 0 || panel.rooms.length === 0) return "na";
  if (!nat) return "wait";
  return sameSheet(nat, size) ? "ok" : "na";
}

/** Текст отметки: «Наложение: …»; пусто — null (нечего отправлять). */
export function overlayComment(text: string): string | null {
  const t = text.trim();
  return t ? `${OVERLAY_PREFIX}${t}`.slice(0, TRIAL_MARK_COMMENT_MAX) : null;
}

type Pt = readonly [number, number];
/** Отрезок проёма вдоль ближайшей стены: центр проёма, ширина — по направлению стены. Стен нет — null. */
export function openingSegment(panel: TrialOwnerPanel, o: TrialOwnerPanel["openings"][number]): { a: Pt; b: Pt; t: number } | null {
  let best: { d: number; ux: number; uy: number; t: number } | null = null;
  for (const w of panel.walls) {
    const dx = w.b[0] - w.a[0], dy = w.b[1] - w.a[1], len = Math.hypot(dx, dy);
    if (len < 1) continue;
    const s = Math.max(0, Math.min(1, ((o.c[0] - w.a[0]) * dx + (o.c[1] - w.a[1]) * dy) / (len * len)));
    const d = Math.hypot(o.c[0] - (w.a[0] + s * dx), o.c[1] - (w.a[1] + s * dy));
    if (!best || d < best.d) best = { d, ux: dx / len, uy: dy / len, t: w.t };
  }
  if (!best) return null;
  const h = o.widthCm / 2;
  return { a: [o.c[0] - best.ux * h, o.c[1] - best.uy * h], b: [o.c[0] + best.ux * h, o.c[1] + best.uy * h], t: best.t };
}
