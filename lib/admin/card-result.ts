// Карточка загрузки, блок «Результат» (план Астры №485, M3 c-kartochka): связывает автора, состояние задания и доступный результат — тур.
// Чистая функция из настоящих данных карточки (`CardData` от `lib/admin/card.ts`): своих чисел не выдумывает, нет данных — честно «нет данных» серым, зелёным — никогда.
// Единственный источник слов блока: страница (`components/lk/UploadResult.tsx`) берёт отсюда всё, тест — отсюда же.

import type { CardData } from "@/lib/admin/card-view";
import type { UploadStatus } from "@/lib/admin/uploads-view";

/** `warn` — тур собран, но покупатель его ещё не видит (ссылка не активирована): жёлтым, не зелёным. */
export type ResultTone = "ok" | "gray" | "warn" | "bad";

export type CardResult = {
  /** Автор: кто загрузил; у задания до миграции 095 автора нет — «нет данных» серым. */
  author: { text: string; tone: "ok" | "gray" };
  /** Состояние задания простыми словами и его цвет: зелёный только у готового тура. */
  state: { text: string; tone: ResultTone };
  /** Доступный результат: адрес тура (готов и ссылка ещё действует) либо причина, почему результата нет. */
  result: { text: string; tone: ResultTone; tourUrl: string | null };
};

export const NO_DATA = "нет данных";

/** Почему результата нет — по статусу задания. `done` здесь — только «готово, но ссылки уже нет» (срок тура вышел). */
const NO_RESULT: Record<UploadStatus, { text: string; tone: ResultTone }> = {
  queued: { text: "В очереди — результата ещё нет", tone: "gray" },
  running: { text: "Собирается — результата ещё нет", tone: "gray" },
  failed: { text: "Не получилось — результата нет", tone: "bad" },
  cancelled: { text: "Отменено — результата нет", tone: "gray" },
  expired: { text: "Срок тура вышел — результата больше нет", tone: "gray" },
  revoked: { text: "Партнёр снял публикацию — результата нет", tone: "gray" },
  done: { text: "Срок тура вышел — результата больше нет", tone: "gray" },
};

const STATE_TEXT: Record<UploadStatus, string> = {
  queued: "В очереди",
  running: "В работе",
  done: "Тур готов",
  failed: "Ошибка",
  cancelled: "Отменено",
  expired: "Истёк срок",
  revoked: "Снято",
};

/** Тур собран, а ссылка покупателя ещё закрыта (агент не нажал «Подтвердить планировку», `activation: "no"`): результата у покупателя нет — без кнопок. */
export const NOT_ACTIVE_RESULT = "Тур собран, но покупатель его ещё не видит — ссылка не активирована";

export function cardResult(c: Pick<CardData, "author" | "status" | "buyerUrl" | "activation">): CardResult {
  const author = c.author ? { text: c.author, tone: "ok" as const } : { text: NO_DATA, tone: "gray" as const };
  const tour = c.status === "done" && c.buyerUrl ? c.buyerUrl : null;
  const state = { text: STATE_TEXT[c.status], tone: (c.status === "done" ? "ok" : c.status === "failed" ? "bad" : "gray") as ResultTone };
  // «Открыто» (`open`, задание без ключа агента) и «активирована» (`yes`) — тур покупатель видит; «не активирована» (`no`) — ещё нет.
  if (tour && c.activation === "no") return { author, state: { text: "Ждёт подтверждения", tone: "warn" }, result: { text: NOT_ACTIVE_RESULT, tone: "warn", tourUrl: null } };
  if (tour) return { author, state, result: { text: "Тур 3D готов — можно открыть и скопировать адрес", tone: "ok", tourUrl: tour } };
  return { author, state: c.status === "done" ? { text: "Истёк срок", tone: "gray" } : state, result: { ...NO_RESULT[c.status], tourUrl: null } };
}
