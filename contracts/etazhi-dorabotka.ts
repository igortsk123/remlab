// Контракт «Доработать» на этажах (план etazhi-dorabotka-01, T-20261208-23): тела ручек `/api/etazhi/dorabotka` (страница)
// и `/api/etazhi/dorabotka/worker` (воркер DEV). Числа потолков — `lib/etazhi/dorabotka.json`.

import { z } from "zod";
import CFG from "@/lib/etazhi/dorabotka.json";

const slug = z.string().regex(/^[a-z0-9][a-z0-9-]{0,79}$/);
const metry = z.number().finite().min(-1000).max(1000);

/** Рамка в метрах плана (x вправо, y вниз) или «весь план». */
export const dorabotkaOblast = z.union([
  z.literal("ves_plan"),
  z.object({ x1: metry, y1: metry, x2: metry, y2: metry }).strict()
    .refine((r) => r.x2 > r.x1 && r.y2 > r.y1, { message: "empty frame" }),
]);

export const dorabotkaIn = z.object({
  stranica: slug,
  list: slug,
  /** Версия листа, поверх которой правим: 1 — как на странице, 2+ — прежняя доработка. */
  baza: z.number().int().min(1).max(999).default(1),
  /** Этаж плана (`levels[].id`); null — первый. */
  uroven: z.string().regex(/^[A-Za-z0-9_.-]{1,40}$/).nullable().default(null),
  oblast: dorabotkaOblast,
  tekst: z.string().trim().min(1).max(CFG.tekst_max),
  request_id: z.string().regex(/^[A-Za-z0-9_-]{8,64}$/),
}).strict();

/** Итог проверки «вне рамки не тронуто»: только пометка, не отказ (владелец, TG 4645). */
export const dorabotkaVne = z.object({
  n: z.number().int().nonnegative(),
  elementy: z.array(z.object({ uroven: z.string(), vid: z.string(), id: z.string(), chto: z.string() })).max(200),
});

export const dorabotkaWorkerIn = z.discriminatedUnion("ishod", [
  z.object({
    ishod: z.literal("gotovo"),
    id: z.string(), lease: z.string(),
    versiya: z.number().int().min(2).max(999),
    plan: z.record(z.string(), z.unknown()),
    result: z.record(z.string(), z.unknown()),
    vne: dorabotkaVne,
    zametki: z.string().max(4000),
    sek: z.number().nonnegative(),
  }),
  z.object({ ishod: z.literal("otkaz"), id: z.string(), lease: z.string(), prichina: z.string().max(2000) }),
  /** «позже»: лимит подписки или нет входа — задание возвращается в очередь, попытка не тратится. */
  z.object({ ishod: z.literal("pozzhe"), id: z.string(), lease: z.string(), prichina: z.string().max(2000) }),
]);

export type DorabotkaIn = z.infer<typeof dorabotkaIn>;
export type DorabotkaWorkerIn = z.infer<typeof dorabotkaWorkerIn>;
