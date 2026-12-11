// «Доработать» на странице листа сотни (T-20261210-p-dorabotka; совет 262, п.4): текст «что исправить» — не короче трёх букв.
// Правило кнопки «Отправить». Контракт ручки (`contracts/etazhi-dorabotka.ts`) пока принимает от 1 символа — поднять до TEKST_MIN там отдельным шагом.

import CFG from "@/lib/etazhi/dorabotka.json";

export const TEKST_MIN = 3;
export const TEKST_MAX: number = CFG.tekst_max;

/** Буквы и цифры без пробелов и знаков: «..» и «   » не текст. */
export const znakov = (t: string): number => (t.match(/[\p{L}\p{N}]/gu) ?? []).length;

export const tekstGodnyj = (t: string): boolean => znakov(t) >= TEKST_MIN && t.trim().length <= TEKST_MAX;

/** Подсказка под полем: пусто — всё хорошо. */
export function podskazkaTeksta(t: string): string {
  if (t.trim().length > TEKST_MAX) return `Не больше ${TEKST_MAX} знаков`;
  return znakov(t) >= TEKST_MIN ? "" : `Напишите, что исправить (от ${TEKST_MIN} букв)`;
}

/** Счётчик «123 / 1000» у поля. */
export const schyotchik = (t: string): string => `${t.length} / ${TEKST_MAX}`;
