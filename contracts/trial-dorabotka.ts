// Контракт «Поправить рамкой» на /try (Z44, план `T-20261217-z44-plan/plan.md` v3, кусок К0): запрос с рамками, статус для страницы, действия
// «принять / вернуть / отменить». Имена полей — по `razbivka.md` § 4; остальные куски (К4 ручка и таблица, К6 кнопка и табы, К7 рамки на странице)
// пишут по ним, не переименовывая. Числа (2 правки, ≤5 рамок) — только `lib/trial/dorabotka.json`. Рамки — в метрах ПЛАНА,
// x вправо, y вниз; на фото рамка лишь ориентир. «Этажи» (`contracts/etazhi-dorabotka.ts`) не трогаем: там своя связка, в проде.

import { z } from "zod";
import CFG from "@/lib/trial/dorabotka.json";

/** Числа из `lib/trial/dorabotka.json` — единственный источник; здесь только имена для потребителей. */
export const DORABOTKA_PRAVOK_MAX = CFG.pravok_max;
export const DORABOTKA_RAMOK_MAX = CFG.ramok_max;

/** Метры плана: до 2 м левее/выше нуля (рамку можно тянуть за контур — балкон, который не нарисован; тот же предел Z44R_OUT на странице), с запасом до 1000 м. */
export const DORABOTKA_ZA_KONTUR_M = 2;
const metry = z.number().finite().min(-DORABOTKA_ZA_KONTUR_M).max(1000);
const versiya = z.number().int().min(1).max(999);
const requestId = z.string().regex(/^[A-Za-z0-9_-]{8,64}$/);
/** Ключ правки из ссылки агента (как у `trialRebuildIn`, `trialAreasIn`): право — только у него, покупатель ключа не получает. */
const klyuch = z.string().regex(/^[A-Za-z0-9_-]{22}$/);

/** Одна область: прямоугольник в метрах (правее и ниже левого верхнего угла, не нулевой) или `"ves_plan"` — весь план. */
export const dorabotkaOblastM = z.union([
  z.literal("ves_plan"),
  z.object({ x1: metry, y1: metry, x2: metry, y2: metry }).strict()
    .refine((r) => r.x2 > r.x1 && r.y2 > r.y1, { message: "empty or inverted frame" }),
]);
export type DorabotkaOblastM = z.infer<typeof dorabotkaOblastM>;

/** Рамка запроса: `n` — номер на экране (1…ramok_max, у рамок запроса разные), `uroven` — этаж плана (`levels[].id`), null — единственный/первый. */
export const dorabotkaOblast = z.object({
  n: z.number().int().min(1).max(DORABOTKA_RAMOK_MAX),
  uroven: z.string().regex(/^[A-Za-z0-9_.-]{1,40}$/).nullable().default(null),
  oblast_m: dorabotkaOblastM,
}).strict();
export type DorabotkaOblast = z.infer<typeof dorabotkaOblast>;

/** «На доработку»: 1–5 рамок, текста человека нет (владелец TG 6550; тело со `tekst` — отказ схемы). `baza` — версия задания,
 *  поверх которой правим: должна быть показанной сейчас (иначе 409 `stale`). `request_id` — повтор нажатия не даёт второй правки. */
export const trialDorabotkaIn = z.object({
  k: klyuch,
  baza: versiya,
  oblasti: z.array(dorabotkaOblast).min(1).max(DORABOTKA_RAMOK_MAX)
    .refine((a) => new Set(a.map((o) => o.n)).size === a.length, { message: "duplicate n" }),
  request_id: requestId,
}).strict();
export type TrialDorabotkaIn = z.infer<typeof trialDorabotkaIn>;

/** Решение человека по ответу на запрос: «Принять» (версия остаётся), «Вернуть» (прежняя версия), «Отменить» (запрос из очереди, версии нет).
 *  `request_id` — того запроса, о котором решение. */
const trialDorabotkaReshenieIn = z.object({
  k: klyuch,
  delo: z.enum(["prinyat", "vernut", "otmenit"]),
  request_id: requestId,
}).strict();

/** «Выбрать версию» (листание К7в): `nomer_versii` — 0 исходная, 1 первая правка, 2 вторая. Сервер делает её текущей НОВЫМ номером тура (байты копируются
 *  вперёд, прежние версии целы), правка не тратится. `request_id` — свой у каждого нажатия (не запроса «На доработку»): повтор — тот же ответ. */
const trialDorabotkaVybratIn = z.object({
  k: klyuch,
  delo: z.literal("vybrat"),
  nomer_versii: z.number().int().min(0).max(2),
  request_id: requestId,
}).strict();

export const trialDorabotkaDeloIn = z.discriminatedUnion("delo", [
  trialDorabotkaReshenieIn.extend({ delo: z.literal("prinyat") }),
  trialDorabotkaReshenieIn.extend({ delo: z.literal("vernut") }),
  trialDorabotkaReshenieIn.extend({ delo: z.literal("otmenit") }),
  trialDorabotkaVybratIn,
]);
export type TrialDorabotkaDeloIn = z.infer<typeof trialDorabotkaDeloIn>;

/** Тело ручки `POST /api/trial/<id>/dorabotka`: запрос (без `delo`) или решение (с `delo`). */
export const trialDorabotkaBody = z.union([trialDorabotkaIn, trialDorabotkaDeloIn]);

/** Состояние правки: `net` — не заказывали, `ochered` — ждёт, `idet` — система правит, `gotovo` — результат ждёт «Принять / Вернуть», `sboj` — не получилось. */
export const dorabotkaSostoyanie = z.enum(["net", "ochered", "idet", "gotovo", "sboj"]);
export type DorabotkaSostoyanie = z.infer<typeof dorabotkaSostoyanie>;

/** Версия плана для листалки: `nomer` 0 исходная / 1 первая / 2 вторая правка (по порядку УДАВШИХСЯ правок), `versiya_tura` — номер тура, под которым она
 *  лежит сейчас (после ручных правок «Сохранить» он новее), `tekushchaya` — показана сейчас, `ruchnaya` — после правки рамкой её правили руками. */
export const dorabotkaVersiya = z.object({
  nomer: z.number().int().min(0).max(2),
  podpis: z.enum(["iskhodnaya", "pervaya", "vtoraya"]),
  versiya_tura: z.number().int().min(1).max(999),
  tekushchaya: z.boolean(),
  ruchnaya: z.boolean().optional(),
}).strict();
export type DorabotkaVersiya = z.infer<typeof dorabotkaVersiya>;

/** Статус для страницы: «осталось N из 2», состояние, показанная версия, версии для листалки (нет удавшихся правок — пустой список). */
export const trialDorabotkaStatus = z.object({
  ostalos: z.number().int().min(0).max(DORABOTKA_PRAVOK_MAX),
  sostoyanie: dorabotkaSostoyanie,
  versiya: z.number().int().min(0).max(999),
  versii: z.array(dorabotkaVersiya).max(3).optional(),
}).strict();
export type TrialDorabotkaStatus = z.infer<typeof trialDorabotkaStatus>;

/** Поле `dorabotka` в ответах ручки и в `GET edits` страницы (К4 кладёт его в `contracts/trial.ts` только этим полем). */
export const trialDorabotkaView = z.object({ dorabotka: trialDorabotkaStatus }).strict();
export type TrialDorabotkaView = z.infer<typeof trialDorabotkaView>;

/** Отказы ручки (закрытый список): `idet_pravka` 409 — «выбрать версию», пока правка рамкой в очереди или идёт; `uzhe_podtverzhdeno` 409 — «выбрать версию»
 *  после «Подтвердить планировку»; `busy` 409 — идёт предыдущая; `stale` 409 — `baza` не равна показанной версии; `limit` 429 — 2 из 2 использованы;
 *  `pozzhe` — занято окно подписки, правка не потрачена; `zakryto` 403 — после «Подтвердить планировку» или ключ не агента. */
export const trialDorabotkaOtkaz = z.enum(["busy", "stale", "limit", "pozzhe", "zakryto", "idet_pravka", "uzhe_podtverzhdeno"]);
export type TrialDorabotkaOtkaz = z.infer<typeof trialDorabotkaOtkaz>;
