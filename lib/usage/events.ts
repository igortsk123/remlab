// Закрытый список событий использования (Z177, зона З; контракт kontrakt-z.md § 2.3). Здесь ТОЛЬКО то, чего нет в таблицах заданий и журнала лимита.
// Каждое событие — своя схема `detail` (zod): лишние поля отсекаются, размер ограничен. Имена в стиле плана Astra § 6.2 (`группа.событие`).

import { z } from "zod";
import { REBUILD_ERR } from "@/lib/trial/rebuild-kody";

export type Channel = "lk" | "try" | "api" | "buyer" | "system";
export const CHANNELS: readonly Channel[] = ["lk", "try", "api", "buyer", "system"];
export const DEVICES = ["mobile", "tablet", "desktop"] as const;
export type Device = (typeof DEVICES)[number];

/** Потолок строк на один визит покупателя (боты, зациклившийся скрипт); сверх — молча отбрасываем. */
export const MAX_ROWS_PER_VISIT = 200;
/** Потолок «активных секунд» визита: 3 часа. */
export const MAX_ACTIVE_SEC = 10_800;
/** Запас на задержку первого пульса при проверке «не больше реально прошедшего». */
export const ACTIVE_GRACE_SEC = 90;

const empty = z.object({});
const staffTarget = z.object({ target_staff_id: z.number().int().min(1).optional() });
const idStr = z.string().regex(/^[A-Za-z0-9_.:-]{1,64}$/);
const hostStr = z.string().regex(/^[a-z0-9]([a-z0-9.-]{0,78}[a-z0-9])?$/);
const causeStr = z.string().regex(/^[a-z0-9_]{1,40}$/);
const versionNum = z.number().int().min(0).max(1_000_000);
/** Шесть состояний фото комнаты (`lib/trial/foto-actual.ts`, `RoomFotoState`). */
export const ROOM_FOTO_STATES = ["none", "queued", "shooting", "ready", "stale", "failed"] as const;
/** Фото (Е, Z4173): поля событий `render.*` — те, что реально шлёт `lib/trial/foto-actual.ts` (`room_key` и `job_id` идут колонками, не в `detail`). `version` — версия данных тура, обязательна у каждого
 *  события фото: по ней история отвечает «какая версия комнаты снята». Лишние поля отсекаются схемой, необязательные могут отсутствовать. */
const render = z.object({
  version: versionNum, cause: causeStr.optional(),
  durationMs: z.number().int().min(0).max(86_400_000).optional(), reason: z.string().max(80).optional(),
  scene_sig: z.string().regex(/^[A-Za-z0-9:_.|-]{1,120}$/).optional(), frame_key: z.string().regex(/^\S{1,200}$/).optional(),
  executor: z.string().regex(/^[a-z0-9_]{1,24}$/).optional(), cost_rub: z.number().min(0).max(100_000).optional(),
});
/** Пересборка (Д, Z4173): имена `rebuild.started|done|failed` и поля — как в `lib/trial/rebuild-events.ts` (`jobId` идёт колонкой). `rebuildId` есть у каждого события — по нему события одной пересборки собираются в историю. */
const rebuildId = z.object({ rebuildId: idStr });

export const EVENTS = {
  // агент и публикация (Г, Б)
  "tour.published": z.object({ by: z.enum(["confirm", "ready"]) }),
  "tour.link_copied": empty,
  "tour.revoked": z.object({ reason: z.enum(["partner", "expired"]).optional() }),
  "agent.open_editor": empty,
  "edit.saved": z.object({ rooms: z.number().int().min(0).max(200).optional() }),
  // покупатель (маяк страницы тура)
  "buyer.open": z.object({ lang: z.string().regex(/^[a-z]{2}(-[A-Za-z]{2})?$/).optional() }),
  "buyer.pulse": z.object({ activeSec: z.number().int().min(0).max(MAX_ACTIVE_SEC) }),
  "buyer.room_view": empty,
  "buyer.view_3d": empty,
  "buyer.photo_view": z.object({ n: z.number().int().min(0).max(999).optional() }),
  "product.open": empty,
  "product.replace": z.object({ from: idStr.optional() }),
  "shop.click": z.object({ host: hostStr }),
  // доступ (А)
  "login.success": empty,
  "staff.created": staffTarget, "staff.changed": staffTarget, "staff.disabled": staffTarget,
  "api_key.created": staffTarget, "api_key.revoked": staffTarget, "perm_code.revoked": staffTarget,
  // приём (В): отказ до создания задания (имя из kontrakt-v § 6; старое `job.rejected` принимается как синоним, см. emit.ts)
  "intake.rejected": z.object({ why: z.string().regex(/^[a-z0-9_]{1,40}$/) }),
  // фото (Е)
  "render.queued": render, "render.started": render, "render.ready": render,
  // устарело: причина и прежнее состояние обязательны — по ним видно, что именно сделало фото неактуальным
  "render.invalidated": render.extend({ cause: causeStr, prev_state: z.enum(ROOM_FOTO_STATES) }),
  // сбой: код причины обязателен (отказ до заказа или сбой исполнителя), `refusal` — отказ, а не сбой
  "render.failed": render.extend({ reason: z.string().min(1).max(80), refusal: z.boolean().optional() }),
  // пересборка (Д)
  "rebuild.started": rebuildId.extend({ kind: z.string().regex(/^[a-z0-9_]{1,40}$/).optional(), attempt: z.number().int().min(0).max(100).optional() }),
  "rebuild.done": rebuildId.extend({
    version: versionNum, cause: causeStr.optional(), durationMs: z.number().int().min(0).max(86_400_000).optional(),
    affectedRooms: z.array(idStr).max(200).optional(),
  }),
  "rebuild.failed": rebuildId.extend({ code: z.enum(REBUILD_ERR) }),
} as const;

export type UsageEventName = keyof typeof EVENTS;
export const isEventName = (s: string): s is UsageEventName => Object.hasOwn(EVENTS, s);

/** События, которые принимает публичная ручка покупателя (`POST /api/usage/buyer`) — по ключу `ev` из маяка. */
export const BUYER_EV: Record<string, UsageEventName> = {
  open: "buyer.open", pulse: "buyer.pulse", room: "buyer.room_view", view3d: "buyer.view_3d", photo: "buyer.photo_view",
  product: "product.open", replace: "product.replace", shop: "shop.click",
};
/** События, которые принимает ручка агента (`POST /api/usage/agent`), с проверкой ключа правки `k`. */
export const AGENT_EV: Record<string, UsageEventName> = { copied: "tour.link_copied", editor: "agent.open_editor" };

/** Поля вызова `usageEvent(name, fields, tx?)`. Компания, автор, канал и признак «тест» при `jobId` подтягиваются из задания, если не заданы. */
export type UsageFields = {
  partnerId?: string | null; staffId?: number | null; jobId?: string | null; channel?: Channel | null;
  sid?: string | null; roomKey?: string | null; itemId?: string | null; device?: Device | null;
  detail?: Record<string, unknown>;
  /** Причина отказа приёма (`intake.rejected`): короткий код, как в kontrakt-v; кладётся в detail. */
  why?: string;
  /** Свой ключ защиты от дублей (Е, В), иначе правило по имени события (`emit.ts:dedupOf`). */
  dedup?: string | null;
  isTest?: boolean;
  /** Время события (тесты); по умолчанию — сейчас. */
  at?: Date;
};
