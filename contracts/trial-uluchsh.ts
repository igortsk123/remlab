// /try С3 «улучшатель плохих фото» (план try-uluchshatel-01, совет 93; TG 2137): типы ручек. Воркер DEV (`tools/floorplan/try_uluchshatel.py:otpravit`)
// шлёт состояние шага и картинку улучшенного (WEBP); страница владельца (Э2, ключ `?o=`) читает состояние и пишет комментарий для обучения.
// Состояния и причины — те же, что CHECK `db/init/051-trial-uluchshatel.sql` и `try_uluchshatel.STATES/WHY`.

import { z } from "zod";
import { trialZadanie } from "@/contracts/trial";

export const ULUCHSH_STATES = ["wait", "ok", "fail", "off"] as const;
export const ULUCHSH_WHY = ["chertezh", "oshibka", "potolok", "limit", "vremya"] as const;
export type UluchshState = (typeof ULUCHSH_STATES)[number];
export type UluchshWhy = (typeof ULUCHSH_WHY)[number];

/** Потолок картинки улучшенного: = `try_uluchshatel.WEBP_MAX`. */
export const ULUCHSH_MAX = 3 * 1024 * 1024;
/** Потолок комментария владельца (как у отметки Э4). */
export const ULUCHSH_COMMENT_MAX = 2000;

/** Воркер → сервер: состояние шага; картинка — base64 WEBP без префикса data:, только при ok/fail (что нарисовано). */
export const trialUluchshIn = z.object({
  id: z.string().min(1).max(64),
  state: z.enum(ULUCHSH_STATES),
  why: z.enum(ULUCHSH_WHY).nullable().optional(),
  webp: z.string().min(16).max(Math.ceil((ULUCHSH_MAX * 4) / 3) + 4).regex(/^[A-Za-z0-9+/]+={0,2}$/).optional(),
  /** Задание, как ушло агенту в этом прогоне (`try_uluchshatel.zadanie_dlya_okna`, совет 110 § 1): кнопка «Задание» в окне Э2 и на Э4 — из него;
   *  нет (кэш, агент не звался) — кнопки нет. Только шаг `uluchsh`, только у ok/fail. */
  zadanie: trialZadanie.refine((z) => z.shag === "uluchsh", { message: "только задание улучшателя" }).optional(),
}).refine((b) => (b.state === "fail") === (b.why != null), { message: "why только у fail" })
  .refine((b) => b.webp === undefined || b.state === "ok" || b.state === "fail", { message: "картинка только у ok/fail" })
  .refine((b) => b.zadanie === undefined || b.state === "ok" || b.state === "fail", { message: "задание только у ok/fail" });
export type TrialUluchshIn = z.infer<typeof trialUluchshIn>;

/** Сервер → страница владельца: шаг был? где он; прошло секунд от загрузки; есть ли картинка; размер листа для текста задания — нет (в тексте {W}×{H}). */
export const trialUluchshView = z.object({
  state: z.enum(ULUCHSH_STATES).nullable(),
  why: z.enum(ULUCHSH_WHY).nullable(),
  sec: z.number().int().nonnegative(),
  image: z.boolean(),
  source: z.boolean(),
  comment: z.string().nullable(),
});
export type TrialUluchshView = z.infer<typeof trialUluchshView>;

/** Страница владельца → сервер: комментарий к улучшению (отметка `learn` с шагом `uluchshatel`). */
export const trialUluchshCommentIn = z.object({ comment: z.string().max(ULUCHSH_COMMENT_MAX) });
