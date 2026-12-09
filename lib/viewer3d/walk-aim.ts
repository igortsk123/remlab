// КУДА ПОКАЗЫВАЕТ КУРСОР ИЛИ ПАЛЕЦ В ПРОГУЛКЕ (T-20261112-36, владелец TG 1737, 1791). Чистая логика без three.js — гоняется тестами.
//
// Луч из точки экрана задевает по порядку: предмет, окно, стену, пол. Решает БЛИЖАЙШЕЕ попадание: то, что видно под курсором.
// Пол за стеной или за диваном не цель (иначе кольцо «просвечивало» бы сквозь стену в закуток). Равные расстояния (окно и
// штора у стекла, предмет вплотную к полу) — приоритет окно > предмет > пол: окно — отдельное действие «подойти» (T-30),
// предмет — выбор, пол — шаг туда.

/**
 * ТЕНЬ СТЫКА — НЕ ПОЛ И НЕ СТЕНА (T-20261209-04 п.4, «ходьба как на /demo»): у комнат с контуром и стыками (`rooms.ts:shade` — `joint-floor:<id>`,
 * `joint-ceiling:<id>`, на стенах — `joint`) тень лежит вровень с полом на расстоянии луча, то же, что до самого пола, и первой попадала под луч:
 * луч «упирался в стену», кольцо не появлялось, тап по полу ничего не делал (на туре этажей; на прямой комнате /demo тени нет). Для выбора цели
 * такие накладки пропускаем — решает то, что под ними (пол, стена, потолок).
 */
export const isShadeOverlay = (name: string): boolean => /^joint(?:-floor|-ceiling)?(?::|$)/.test(name);

export type WalkAimKind = "window" | "item" | "floor" | "none";

/** Расстояния по лучу до первого попадания каждого вида (метры сцены); нет попадания — поле не задано. `block` — стена, дверь,
 *  потолок, предмет, который не выбирается (ТВ над тумбой): закрывает то, что за ним. */
export interface WalkHits {
  window?: number;
  item?: number;
  floor?: number;
  block?: number;
}

/** Допуск «одно и то же место», м: ковёр лежит на полу, рама окна — в толще стены. */
export const AIM_TIE_M = 0.02;

const ORDER: Exclude<WalkAimKind, "none">[] = ["window", "item", "floor"];

export function chooseAim(h: WalkHits, tie = AIM_TIE_M): WalkAimKind {
  const near = Math.min(...ORDER.map((k) => h[k] ?? Infinity));
  if (!Number.isFinite(near)) return "none";
  if (h.block !== undefined && h.block < near - tie) return "none";
  return ORDER.find((k) => h[k] !== undefined && h[k]! <= near + tie) ?? "none";
}

/** Прозрачная ткань на луче (тюль во всю штангу перед стеклом, T-20261112-74): `thru` — расстояние до неё. За ней окно — цель окно
 *  (подойти к нему, тюль выбирают ценником и краем у стены); за ней стена или пол — сама ткань, если ближе прочего предмета.
 *  Ответ — взяла ли цель ткань (тогда `item` = `thru`). */
export function seeThroughWins(h: WalkHits, thru: number | undefined): boolean {
  if (thru === undefined || h.window !== undefined) return false;
  if (h.item !== undefined && h.item < thru) return false;
  h.item = thru;
  return true;
}
