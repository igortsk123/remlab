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

/** Наложение по найденному положению (T-20261202-6, план try-podtyazhka-sten-01 § 19): у панели есть гомография `sheet.h` (см панели → пиксель ИСХОДНОГО листа;
 *  шаг 1 /try взял поиск формы, лист под углом/с наклоном) — план переносится ею в пиксели листа и записывается в см рамки листа `(x0, y0, pxPerCm)`: дальше всё как раньше —
 *  `sheetRect`, общая рамка `vb`, `openingSegment`. Почему перенос плана, а не выправленный лист: исходный лист остаётся честным и той же картинкой, что слева; новой картинки,
 *  хранилища и ключа не нужно; прямая стена гомографией остаётся прямой (толщина и ширина проёма — по местному масштабу). Нет `h` или она вырождена (за краем кадра знаменатель
 *  ≤ 0,05) — панель возвращается как есть (рамка, побайтно как раньше). */
export function onSheet(panel: TrialOwnerPanel): TrialOwnerPanel {
  const s = panel.sheet;
  const h = s?.h;
  if (!s || !h || h.length !== 9) return panel;
  let bad = false;
  const px = (x: number, y: number): [number, number] => {
    const w = h[6]! * x + h[7]! * y + h[8]!;
    if (!(w > 0.05)) { bad = true; return [0, 0]; }
    return [(h[0]! * x + h[1]! * y + h[2]!) / w, (h[3]! * x + h[4]! * y + h[5]!) / w];
  };
  const m = (p: Pt): [number, number] => { const [X, Y] = px(p[0], p[1]); return [(X - s.x0) / s.pxPerCm, (Y - s.y0) / s.pxPerCm]; };
  /** во сколько раз рамка листа растянута в этой точке плана (см рамки на см панели): корень площади образа единичного квадрата. */
  const scaleAt = (p: Pt): number => {
    const e = 10, a = m(p), bx = m([p[0] + e, p[1]]), by = m([p[0], p[1] + e]);
    return Math.sqrt(Math.abs((bx[0] - a[0]) * (by[1] - a[1]) - (bx[1] - a[1]) * (by[0] - a[0]))) / e;
  };
  const walls = panel.walls.map((w) => ({ ...w, a: m(w.a), b: m(w.b), t: w.t * scaleAt([(w.a[0] + w.b[0]) / 2, (w.a[1] + w.b[1]) / 2]) }));
  const rooms = panel.rooms.map((r) => ({ ...r, contour: r.contour.map(m) }));
  const openings = panel.openings.map((o) => ({ ...o, c: m(o.c), widthCm: o.widthCm * scaleAt(o.c) }));
  return bad || walls.some((w) => !(w.t > 0)) || openings.some((o) => !(o.widthCm > 0)) ? panel : { ...panel, walls, rooms, openings };
}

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
