// Уведомления об остатке «по темпу» (Приложение № 2 к договору, п. 9): вместо прежних «15 % последнего пополнения».
// Темп — средний расход за последние 30 дней (принятые генерации за 30 дней ÷ 30, в сутки). Письмо — когда остатка при этом темпе хватит
// менее чем на 14 дней и менее чем на 3 дня; ноль — «исчерпан». Чистые функции — без базы (их зовут и резерв, и тест, и сверка с договором).

import { SUB_TERMS } from "@/lib/subscription/terms";

export const PACE_WINDOW_DAYS: number = SUB_TERMS.paceWindowDays;
export type PaceEvent = { threshold: number; perDay: number };

/** Сколько суток хватит остатка при темпе `perDay` (генераций в сутки); темп 0 — бесконечно (письма не нужны). */
export const daysLeft = (remaining: number, perDay: number): number => (perDay > 0 ? remaining / perDay : Number.POSITIVE_INFINITY);

/** Резерв сдвинул остаток с `before` на `after`: перешёл ли он порог 14 суток или 3 суток (берём более строгий). Ноль не здесь — его ловит «исчерпан». Темп 0 — писем нет.
 *  `perDay` — темп уже с этим резервом, `perDayBefore` — без него (по умолчанию тот же: продление тура в расход-резерв не входит). */
export function paceEvent(before: number, after: number, perDay: number, perDayBefore: number = perDay): PaceEvent | null {
  if (!(perDay > 0) || after <= 0) return null;
  // «Было» — по темпу ДО этого резерва (в расходе его ещё нет), «стало» — по темпу с ним: иначе рост темпа от самого резерва прячет переход порога (Z177-n37: пакет 12 терял «14 суток»)
  const was = daysLeft(before, perDayBefore), now = daysLeft(after, perDay);
  if (was >= SUB_TERMS.criticalDays && now < SUB_TERMS.criticalDays) return { threshold: SUB_TERMS.criticalDays, perDay };
  if (was >= SUB_TERMS.lowDays && now < SUB_TERMS.lowDays) return { threshold: SUB_TERMS.lowDays, perDay };
  return null;
}
