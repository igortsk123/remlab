// Вызывальщик чтения, серверная часть (Z195-Э1, план vyzyvalshchik-01, владелец TG 540): СРОКИ задания знает сервер, а не воркер дома.
//   online и человек /try — ждут свободную подписку 1 мин, ещё 1 мин, потом API;
//   queue («за сутки») — только подписки до 23-го часа, с 23-го часа одна попытка по API, с 24 ч — отказ с возвратом.
// Сервер при выдаче задания (`claim`) присылает воркеру режим и ВОЗРАСТ в секундах (не время — сдвиг часов воркера срок не ломает); воркер кладёт их в окружение чтения,
// решение «подписка / ждать / API» принимает `tools/floorplan/vyzyvalshchik.py` по тем же числам (`tools/floorplan/rules/vyzyvalshchik.json`; тест сверяет их с этим файлом).
// Функции чистые: время приходит параметром, база и сеть не нужны. Поле в ответе claim — только при включённом API партнёров (иначе ответ как на origin/main).

import { TRIAL_ONLINE_API_AFTER_SEC, TRIAL_QUEUE_API_FROM_SEC, TRIAL_QUEUE_FAIL_SEC } from "@/lib/trial/config";

export type JobSpeed = "online" | "queue" | "human";

/** Режим задания: у людей /try (нет партнёра) — `human` (ведут себя как online); у партнёра — его `partner_speed` (пусто — online). */
export const jobSpeed = (partner: boolean, partnerSpeed: string | null | undefined): JobSpeed =>
  !partner ? "human" : partnerSpeed === "queue" ? "queue" : "online";

export type Vyzov = {
  speed: JobSpeed;
  /** Сколько секунд назад задание принято (`created_at`). */
  ageSec: number;
  /** Сколько секунд назад его взяли в первый раз (`started_at`); null — ещё не брали. */
  startedAgoSec: number | null;
  /** Через сколько секунд API станет разрешён (0 — уже можно); для queue — до 23-го часа. */
  apiInSec: number;
  /** Через сколько секунд сервер откажет с возвратом (только queue, 24 ч); у остальных null — их закрывает потолок ожидания и сутки retention. */
  failInSec: number | null;
};

const left = (limit: number, age: number): number => Math.max(0, Math.ceil(limit - age));

export const vyzovOf = (speed: JobSpeed, ageSec: number, startedAgoSec: number | null): Vyzov => ({
  speed,
  ageSec: Math.max(0, Math.round(ageSec)),
  startedAgoSec: startedAgoSec == null ? null : Math.max(0, Math.round(startedAgoSec)),
  apiInSec: left(speed === "queue" ? TRIAL_QUEUE_API_FROM_SEC : TRIAL_ONLINE_API_AFTER_SEC, ageSec),
  failInSec: speed === "queue" ? left(TRIAL_QUEUE_FAIL_SEC, ageSec) : null,
});

/** Queue-задание, которому пора на API (с 23-го часа): очередь считает его уже не «низким приоритетом», иначе при потоке людей и online оно никогда не получило бы последней попытки. */
export const queueLate = (speed: JobSpeed, ageSec: number): boolean => speed === "queue" && ageSec >= TRIAL_QUEUE_API_FROM_SEC;

/** Через сколько секунд вернуть ждущее (`waiting_capacity`) задание в очередь: не позже ближайшей границы срока (2 мин у online/человека; 23 ч и 24 ч у queue), иначе — как просил воркер.
 *  Без этого повтор «через 30 мин» перешагнул бы границу 2 мин (online) или 23-й час (queue). Минимум 1 с. */
export const retryClamp = (speed: JobSpeed, ageSec: number, askedSec: number): number => {
  const borders = speed === "queue" ? [TRIAL_QUEUE_API_FROM_SEC, TRIAL_QUEUE_FAIL_SEC] : [TRIAL_ONLINE_API_AFTER_SEC];
  const ahead = borders.filter((b) => b > ageSec).map((b) => Math.ceil(b - ageSec));
  return Math.max(1, Math.min(askedSec, ...ahead));
};
