import { z } from "zod";

// Z177 зона Е: воркер сообщает сайту, что решил по фото комнат тура (`POST /api/trial/worker/foto-status`). Состояние «готово» воркер НЕ шлёт — его определяет сайт
// по ответу сервиса кадров (`roomPhotoStates`): воркер знает только «заказал» и «отказал, вот код». Тело ≤ 8 КБ.

export const FOTO_STATUS_MAX_BYTES = 8_192;

const id22 = z.string().regex(/^[A-Za-z0-9_-]{22}$/);
const code = z.string().regex(/^[a-z_]{1,40}$/);

export const workerFotoStatusIn = z.object({
  id: id22,
  /** sha256 точных байтов версии данных, по которой воркер заказывал (`trial_jobs.bundle_hash`): другая версия — отчёт не применяется */
  bundleSha: z.string().regex(/^[0-9a-f]{64}$/),
  cause: z.enum(["upload", "edit_room", "edit_opening", "recompute", "confirm", "fon", "edit", "swap", "finish", "manual", "retry"]).optional(),
  rooms: z.array(z.object({
    room: z.string().min(1).max(40),
    state: z.enum(["queued", "refused", "failed"]),
    code: code.optional(),
    variants: z.array(z.string().max(80)).max(20).optional(),
    frameKeys: z.array(z.string().max(80)).max(20).optional(),
    noModel: z.array(z.string().max(60)).max(8).optional(),
    reused: z.boolean().optional(),
    executor: z.enum(["salad", "dev", "cache"]).optional(),
  })).max(40),
});
export type WorkerFotoStatusIn = z.infer<typeof workerFotoStatusIn>;
