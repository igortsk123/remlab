// Данные состояния «подсказка» экрана q70 «Проверка мешей» (Админ; план Астры, задача 379, тип А). Без страницы и без базы: входные числа → ожидаемый вид.
// Источник подписей — макет `maket-vse/vozdukh/q70/maket.html` и `maket-vse/sverka-en-dannye/izvlecheno.json` (ключ q70, состояние podskazka; сверено 01.01.2027).
// Данные — условные (в макете так и написано: «Макет · данные условные»), настоящих людей, телефонов и ключей здесь нет.

export type PodskazkaInput = {
  /** Сколько всего мешей в проверке (макет: 1 236). */
  total: number;
  /** Сколько проверено — «Ок» или «Брак» поставил человек (макет: 412). */
  checked: number;
  /** Просмотрено, но не решено (макет: 980). */
  seenUndecided: number;
  /** Номер партии, с 1 (макет: 3). */
  batchNo: number;
  /** Размер партии (макет: 20). */
  batchSize: number;
  /** Страница списка, с 1; не задана — та же, что номер партии (макет показывает 1 при партии 3). */
  page?: number;
  /** Список не загрузился (состояние «ошибка»). */
  error?: boolean;
};

export type PodskazkaWarning = "seen_exceeds_unchecked" | "pager_differs_from_batch";

export type PodskazkaView =
  | {
      kind: "ok";
      /** «Проверено 412 из 1 236». */
      summary: string;
      /** Доля проверенного, целое 0–100: 100 только когда проверено всё, 0 только когда ничего. */
      percent: number;
      /** Ширина полоски, «33%». */
      barWidth: string;
      /** «Партия 3 из 62». */
      batchLabel: string;
      batchCount: number;
      /** Номера первой и последней вещи партии: 41 и 60. */
      batchFrom: number;
      batchTo: number;
      /** Сколько вещей в этой партии (последняя партия короче). */
      batchItems: number;
      /** Первая подсказка (у счётчика): правила и доля. */
      tipStatus: string;
      /** Вторая подсказка (у «Партия N из M»). */
      tipBatch: string;
      /** «1–20 из 1 236». */
      pager: string;
      /** Чего в данных не сходится. Пусто — данные согласованы. */
      warnings: PodskazkaWarning[];
    }
  | { kind: "pusto"; title: string; text: string; action: string; tipStatus: null; tipBatch: null }
  | { kind: "oshibka"; title: string; text: string; action: string; tipStatus: null; tipBatch: null };

/** Вход из макета. */
export const MAKET_INPUT: PodskazkaInput = { total: 1236, checked: 412, seenUndecided: 980, batchNo: 3, batchSize: 20, page: 1 };

/** Тексты из макета дословно (в числах — обычный пробел, как в макете). Ожидаемое для `MAKET_INPUT`. */
export const MAKET_TEXTS = {
  summary: "Проверено 412 из 1 236",
  tipStatus: "«Ок» и «Брак» ставите вы. «Брак» сам уходит на переделку. Просмотрено, но не решено: 980. Проверено 33 %.",
  tipBatch: "В партии 20 товаров: сейчас с 41 по 60 из 1 236. «3D на сервере» — модели партии уже загружены, их можно крутить.",
  batchLabel: "Партия 3 из 62",
  pager: "1–20 из 1 236",
  pusto: { title: "Мешей пока нет", text: "Модели появятся, когда конвейер сделает 3D.", action: "Открыть «Магазины»" },
  oshibka: { title: "Список не загрузился.", text: "Сбой у нас, отметки целы. Не помогло — напишите в чат.", action: "Обновить" },
} as const;

/** 1236 → «1 236» (обычный пробел, как в макете). Не целое или отрицательное — ошибка. */
export function fmtInt(n: number): string {
  if (!Number.isInteger(n) || n < 0) throw new RangeError(`fmtInt: нужно целое ≥ 0, пришло ${String(n)}`);
  return String(n).replace(/\B(?=(\d{3})+(?!\d))/g, " ");
}

/** «товар / товара / товаров» по числу. */
export function tovarov(n: number): string {
  const m10 = n % 10;
  const m100 = n % 100;
  const form = m10 === 1 && m100 !== 11 ? "товар" : m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14) ? "товара" : "товаров";
  return `${fmtInt(n)} ${form}`;
}

/** Доля проверенного целым числом: 100 — только когда проверено всё, 0 — только когда ничего (иначе 1–99). */
export function percentOf(checked: number, total: number): number {
  if (total <= 0 || checked <= 0) return 0;
  if (checked >= total) return 100;
  return Math.min(99, Math.max(1, Math.round((checked / total) * 100)));
}

const isInt = (n: unknown): n is number => typeof n === "number" && Number.isInteger(n);

/** Собирает вид состояния «подсказка» из чисел. Неверные входные (дробные, отрицательные, проверено больше, чем всего, партия за пределами) — `RangeError`, а не «похожий» ответ. */
export function podskazka(input: PodskazkaInput): PodskazkaView {
  if (input.error) return { kind: "oshibka", ...MAKET_TEXTS.oshibka, tipStatus: null, tipBatch: null };
  const { total, checked, seenUndecided, batchNo, batchSize } = input;
  for (const [name, v] of [["total", total], ["checked", checked], ["seenUndecided", seenUndecided]] as const) {
    if (!isInt(v) || v < 0) throw new RangeError(`podskazka: ${name} — целое ≥ 0, пришло ${String(v)}`);
  }
  if (checked > total) throw new RangeError(`podskazka: проверено (${checked}) больше, чем всего (${total})`);
  if (total === 0) return { kind: "pusto", ...MAKET_TEXTS.pusto, tipStatus: null, tipBatch: null };
  if (!isInt(batchSize) || batchSize < 1) throw new RangeError(`podskazka: batchSize — целое ≥ 1, пришло ${String(batchSize)}`);
  const batchCount = Math.ceil(total / batchSize);
  if (!isInt(batchNo) || batchNo < 1 || batchNo > batchCount) throw new RangeError(`podskazka: партия ${String(batchNo)} вне 1…${batchCount}`);
  const page = input.page ?? batchNo;
  if (!isInt(page) || page < 1 || page > batchCount) throw new RangeError(`podskazka: страница ${String(page)} вне 1…${batchCount}`);

  const batchFrom = (batchNo - 1) * batchSize + 1;
  const batchTo = Math.min(batchNo * batchSize, total);
  const batchItems = batchTo - batchFrom + 1;
  const percent = percentOf(checked, total);
  const pagerFrom = (page - 1) * batchSize + 1;
  const pagerTo = Math.min(page * batchSize, total);

  const warnings: PodskazkaWarning[] = [];
  if (seenUndecided > total - checked) warnings.push("seen_exceeds_unchecked");   // «просмотрено, но не решено» — часть непроверенного, больше его быть не может
  if (page !== batchNo) warnings.push("pager_differs_from_batch");                  // пока размер страницы = размеру партии, страница должна совпадать с партией

  return {
    kind: "ok",
    summary: `Проверено ${fmtInt(checked)} из ${fmtInt(total)}`,
    percent,
    barWidth: `${percent}%`,
    batchLabel: `Партия ${fmtInt(batchNo)} из ${fmtInt(batchCount)}`,
    batchCount,
    batchFrom,
    batchTo,
    batchItems,
    tipStatus: `«Ок» и «Брак» ставите вы. «Брак» сам уходит на переделку. Просмотрено, но не решено: ${fmtInt(seenUndecided)}. Проверено ${percent} %.`,
    tipBatch: `В партии ${tovarov(batchItems)}: сейчас с ${fmtInt(batchFrom)} по ${fmtInt(batchTo)} из ${fmtInt(total)}. «3D на сервере» — модели партии уже загружены, их можно крутить.`,
    pager: `${fmtInt(pagerFrom)}–${fmtInt(pagerTo)} из ${fmtInt(total)}`,
    warnings,
  };
}
