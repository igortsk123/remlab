// ОБОЛОЧКА КОМНАТЫ С КОНТУРОМ ДЛЯ РЕНДЕРА (T-20261217-z68-foto-kontur, владелец TG 7427: «должен рисовать ровно по той сцене, которая есть»).
// Фото по кнопке (Blender) строило пол, стены и потолок прямоугольником W×D, хотя просмотрщик (`rooms.ts:buildPolyRoom`) рисует их по
// контуру `room.poly`. Здесь — те же числа, что у просмотрщика: рамки стен (`edgeFrames`, вдвинутые на `WALL_INSET_CM`), куски стен вокруг
// проёмов (`wallRects`, проёмы `polyOpenings` со сдвигом `shiftCm`) и внешний контур плит. Blender только строит по ним геометрию.
// Модуль чистый (без three.js): гоняется в vitest. Координаты — сантиметры от угла комнаты (`rectCm.x/y`), оси плана (y → Blender −y).

import type { Opening, Room } from "@/contracts/apartment";
import { WALL_INSET_CM } from "@/lib/configurator/wall-art-geo";
import { openingIR, wallRects } from "@/lib/viewer3d/opening-ir";
import { edgeFrames, type Pt } from "@/lib/viewer3d/poly-geometry";

/** Толщина плит стен, пола и потолка наружу (как `THICK` в `render_cycles.py` у коробки). */
export const SHELL_THICK_CM = 12;

export interface ShellCut {
  kind: string;
  u0: number;
  u1: number;
  bottom: number;
  top: number;
}

export interface ShellWall {
  /** Номер ребра контура: от `poly[edge]` к `poly[edge+1]`. */
  edge: number;
  /** Лицо стены: начало (u=0), единичное направление вдоль, длина между сшитыми углами. */
  ox: number;
  oy: number;
  dx: number;
  dy: number;
  lengthCm: number;
  /** Углы тыла плиты (тот же миттер, вдвинутый наружу на `thicknessCm`): у начала и у конца стены. */
  backStart: Pt;
  backEnd: Pt;
  /** Куски стены вокруг проёмов: вдоль `[u0,u1]`, высота `[v0,v1]`. */
  rects: { u0: number; u1: number; v0: number; v1: number }[];
  /** Вырезы проёмов (для «коридора» за дверью и вида за окном). */
  cuts: ShellCut[];
}

export interface ShellExport {
  thicknessCm: number;
  /** Контур комнаты (как `room.poly`), от угла комнаты. */
  poly: Pt[];
  /** Внешний контур плит пола и потолка: тыльные углы стен по порядку рёбер. */
  outer: Pt[];
  walls: ShellWall[];
}

/** Оболочка по контуру; нет контура или он вырожден (ребро короче 1 мм) — `undefined` (рендер строит прежнюю коробку). */
export function shellOf(r: Room): ShellExport | undefined {
  const poly = r.poly as Pt[] | undefined;
  if (!poly || poly.length < 3) return undefined;
  const local: Pt[] = poly.map(([x, y]) => [x - r.x, y - r.y]);
  const inner = edgeFrames(local, WALL_INSET_CM);
  const back = edgeFrames(local, -SHELL_THICK_CM);
  if (inner.some((f) => !f || f.lengthCm < 1) || back.some((f) => !f)) return undefined;
  const walls: ShellWall[] = inner.map((fr, i) => {
    const f = fr!, bk = back[i]!;
    const ops: Opening[] = (r.polyOpenings ?? []).filter((o) => o.edge === i).map((o) => ({ ...o, offsetCm: o.offsetCm + f.shiftCm }));
    return {
      edge: i, ox: f.ox, oy: f.oy, dx: f.dx, dy: f.dy, lengthCm: f.lengthCm,
      backStart: [bk.ox, bk.oy],
      backEnd: [bk.ox + bk.dx * bk.lengthCm, bk.oy + bk.dy * bk.lengthCm],
      rects: wallRects(f.lengthCm, r.heightCm, ops),
      cuts: ops.map((o) => ({ kind: o.kind, ...openingIR(o, { wallHeightCm: r.heightCm }).cut })),
    };
  });
  return { thicknessCm: SHELL_THICK_CM, poly: local, outer: walls.map((w) => w.backStart), walls };
}
