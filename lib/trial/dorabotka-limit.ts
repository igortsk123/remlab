// «Поправить рамкой» на /try (Z44, К4): сколько правок осталось и в каком состоянии запрос. Чистые функции, без базы — их читают и ручка
// (`repo-dorabotka.ts`), и статус страницы (`repo-plan-status.ts`). Число правок — `lib/trial/dorabotka.json` (2 на задание), суточного лимита нет.
//
// Состояние запроса выводится из двух мест: решение человека (`trial_dorabotki.reshenie`) и ход очереди (`trial_rebuilds.status` строки `oblast`):
//   queued → ochered, running → idet, done → gotovo (ждёт «Принять / Вернуть»), failed → sboj; решение: otmeneno / prinyato / vernuto.
// Правку тратят: ждёт, идёт, готово, принято, возвращено. Не тратят: сбой (в т. ч. `pozzhe` — занято окно подписки) и «Отменить».
// «Идёт» считается потраченной сразу (как на макете: «Осталось 1 из 2» уже пока ждёшь).

import { DORABOTKA_PRAVOK_MAX, type DorabotkaSostoyanie, type TrialDorabotkaStatus } from "@/contracts/trial-dorabotka";

export type DorabotkaReshenie = "otmeneno" | "prinyato" | "vernuto";
export type DorabotkaRebuildStatus = "queued" | "running" | "done" | "failed";
/** Полное состояние запроса (в статус страницы уходит сжатое: `DorabotkaSostoyanie`). */
export type DorabotkaEff = "ochered" | "idet" | "gotovo" | "sboj" | "otmeneno" | "prinyato" | "vernuto";

/** Выключатель «Поправить рамкой» (по умолчанию ВЫКЛ): ручка отвечает 404, статус в `edits` не отдаётся. */
export const dorabotkaOn = (env: Record<string, string | undefined> = process.env): boolean => env.TRIAL_DORABOTKA === "1";

export function dorabotkaEff(reshenie: DorabotkaReshenie | null, rebuild: DorabotkaRebuildStatus | null): DorabotkaEff {
  if (reshenie) return reshenie;
  if (rebuild === "queued") return "ochered";
  if (rebuild === "running") return "idet";
  if (rebuild === "done") return "gotovo";
  return "sboj";   // сбой очереди или строки очереди уже нет — запрос не выполнится
}

/** Ждёт ответа системы или решения человека: новый запрос поверх такого нельзя (`busy`). */
export const dorabotkaPending = (e: DorabotkaEff): boolean => e === "ochered" || e === "idet" || e === "gotovo";

const SPENT: ReadonlySet<DorabotkaEff> = new Set<DorabotkaEff>(["ochered", "idet", "gotovo", "prinyato", "vernuto"]);

/** Осталось правок из `DORABOTKA_PRAVOK_MAX`. */
export const dorabotkaOstalos = (all: readonly DorabotkaEff[]): number =>
  Math.max(0, DORABOTKA_PRAVOK_MAX - all.filter((e) => SPENT.has(e)).length);

const SOSTOYANIE: Record<DorabotkaEff, DorabotkaSostoyanie> = {
  ochered: "ochered", idet: "idet", gotovo: "gotovo", sboj: "sboj", otmeneno: "net", prinyato: "net", vernuto: "net",
};

/** Статус для страницы по запросам задания (по порядку номеров) и показанной версии: состояние — последнего запроса. */
export function dorabotkaStatus(all: readonly DorabotkaEff[], versiya: number): TrialDorabotkaStatus {
  const last = all[all.length - 1];
  return { ostalos: dorabotkaOstalos(all), sostoyanie: last ? SOSTOYANIE[last] : "net", versiya: Math.min(Math.max(versiya, 0), 999) };
}
