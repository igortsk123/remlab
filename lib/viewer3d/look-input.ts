// ВЗГЛЯД ПАЛЬЦЕМ В 3D-ТУРЕ — ОДНА НАСТРОЙКА НА ВСЕ СТРАНИЦЫ (владелец TG 4449/4450: «как в панорамах / Street View: палец тащит картинку,
// свайп вниз — взгляд вверх»; «чтоб на любых ссылках так было»).
//
// Мышь (ПК) не меняем: перетаскивание мышью — «поворот головы» (вниз → взгляд вниз), как было. Касание и перо — прямое «тащу картинку»:
// палец вниз — картинка едет вниз, значит взгляд идёт ВВЕРХ. По горизонтали у `Viewer.look` картинка и так тащится (положительный dx → поворот
// налево), поэтому знак меняется только у вертикали.
//
// Кто подключён (проверяет `tests/unit/look-kasanie-znak.test.ts`, каждая страница — `e2e/tur-svajp.spec.ts`):
//   • `Viewer.look(dx, dy, pointerType)` — общий движок: шаблон тура `tools/scout/flat215-demo/index.html` (/demo, /try, try-pokaz, сотня,
//     встройки, туры застройщика — три точки вызова) и `/flat` (`components/flat3d/Scene3D.tsx`);
//   • Planwalk «Пройтись в 3D» (`public/vendor/planwalk/planwalk.html`) — своя сборка, числа там продублированы (`LOOK_TOUCH_Y_SIGN` = `TOUCH_LOOK_Y_SIGN`, `LOOK_TOUCH_X_SIGN` = `PLANWALK_TOUCH_X_SIGN`), тест сверяет с этим файлом.
// Новое управление взглядом касанием — только через `lookDy`/`Viewer.look` с типом указателя; тест ловит вызов `.look(` без него.

/** Знак вертикали взгляда для касания и пера: −1 — свайп вниз смотрит вверх (картинку «тащим»); +1 — как у мыши. */
export const TOUCH_LOOK_Y_SIGN = -1;

/**
 * Знак горизонтали ТОЛЬКО у Planwalk (`public/vendor/planwalk/planwalk.html`, `LOOK_TOUCH_X_SIGN`): там угол `yaw` растёт вправо, и палец вправо
 * поворачивал взгляд вправо (картинка уезжала от пальца). −1 — палец вправо поворачивает налево, картинка едет за пальцем. У `Viewer.look`
 * горизонталь и так «тащит» — для движка этой настройки нет (владелец: Planwalk — как остальные туры, TG 4449/4450, директор 22.12 «❓26 да»).
 */
export const PLANWALK_TOUCH_X_SIGN = -1;

/** Палец или перо на экране (прямое перетаскивание картинки); мышь и вызов из кода (тип не указан) — нет. */
export function isDirectPointer(pointerType?: string): boolean {
  return pointerType === "touch" || pointerType === "pen";
}

/** Сдвиг по вертикали в «мышиной» системе `Viewer.look` (положительный — взгляд вниз) для данного указателя. */
export function lookDy(dyPx: number, pointerType?: string): number {
  if (dyPx === 0 || !isDirectPointer(pointerType)) return dyPx;
  return dyPx * TOUCH_LOOK_Y_SIGN;
}
