// «Доработать» на листе сотни (T-20261210-p-dorabotka; совет 262, п.2.5 и (д)): рамка плана (метры) → рамка на ФОТО листа (доли картинки).
// Тот же расчёт, что у воркера (`tools/floorplan/dorabotka_core.py::ramka_px`): аффинная привязка по концам стен этажа
// (from↔px_from, to↔px_to), наименьшие квадраты. На листе с перспективой это приближение. Привязать нельзя — null: рамку на фото не рисуем.

import type { Oblast } from "@/lib/etazhi/stranica/api";
import type { Dolya } from "@/lib/etazhi/stranica/geom";

type T = [number, number];
type Stena = { from?: unknown; to?: unknown; px_from?: unknown; px_to?: unknown };
type Plan = { image_px?: unknown; levels?: { id?: unknown; walls?: Stena[] }[] };

const tochka = (v: unknown): v is T => Array.isArray(v) && v.length === 2 && v.every((x) => typeof x === "number" && Number.isFinite(x));

/** Решить 3×3 (правило Крамера). null — вырожденная система (точки на одной прямой или их меньше трёх). */
function reshit3(a: number[][], b: number[]): number[] | null {
  const det = (m: number[][]): number =>
    m[0]![0]! * (m[1]![1]! * m[2]![2]! - m[1]![2]! * m[2]![1]!) - m[0]![1]! * (m[1]![0]! * m[2]![2]! - m[1]![2]! * m[2]![0]!) + m[0]![2]! * (m[1]![0]! * m[2]![1]! - m[1]![1]! * m[2]![0]!);
  const d = det(a);
  const maxEl = Math.max(...a.flat().map(Math.abs), 1);
  if (Math.abs(d) < 1e-9 * maxEl ** 3) return null;
  return [0, 1, 2].map((k) => det(a.map((row, i) => row.map((x, j) => (j === k ? b[i]! : x)))) / d);
}

/** `uroven` — id этажа рамки; null — первый. */
export function ramkaNaFoto(plan: unknown, oblast: Oblast, uroven: string | null): Dolya | null {
  const p = plan as Plan | null;
  const wh = p?.image_px;
  if (!Array.isArray(wh) || !(wh[0] > 0) || !(wh[1] > 0)) return null;
  const [W, H] = wh as [number, number];
  if (oblast === "ves_plan") return { x: 0, y: 0, w: 1, h: 1 };
  const levels = p?.levels ?? [];
  const lv = uroven == null ? levels[0] : levels.find((l) => l.id === uroven);
  if (!lv) return null;
  const m: number[][] = [], px: T[] = [];
  for (const w of lv.walls ?? []) {
    for (const [a, b] of [[w.from, w.px_from], [w.to, w.px_to]] as const) {
      if (tochka(a) && tochka(b)) { m.push([a[0], a[1], 1]); px.push(b); }
    }
  }
  if (m.length < 3) return null;
  // нормальные уравнения (MᵀM)·A = MᵀP, по одному столбцу на X и Y пикселя
  const mtm = [0, 1, 2].map((i) => [0, 1, 2].map((j) => m.reduce((s, r) => s + r[i]! * r[j]!, 0)));
  const ax = reshit3(mtm, [0, 1, 2].map((i) => m.reduce((s, r, k) => s + r[i]! * px[k]![0], 0)));
  const ay = reshit3(mtm, [0, 1, 2].map((i) => m.reduce((s, r, k) => s + r[i]! * px[k]![1], 0)));
  if (!ax || !ay) return null;
  const ugly = [[oblast.x1, oblast.y1], [oblast.x1, oblast.y2], [oblast.x2, oblast.y1], [oblast.x2, oblast.y2]] as const;
  const xs = ugly.map(([x, y]) => ax[0]! * x + ax[1]! * y + ax[2]!), ys = ugly.map(([x, y]) => ay[0]! * x + ay[1]! * y + ay[2]!);
  const zazhat = (v: number, max: number): number => Math.min(Math.max(v, 0), max);
  const x1 = zazhat(Math.min(...xs), W), x2 = zazhat(Math.max(...xs), W), y1 = zazhat(Math.min(...ys), H), y2 = zazhat(Math.max(...ys), H);
  if (x2 - x1 <= 0 || y2 - y1 <= 0) return null;                // рамка целиком за листом
  return { x: x1 / W, y: y1 / H, w: (x2 - x1) / W, h: (y2 - y1) / H };
}
