// Автор и канал нового задания (Z177 зона А, kontrakt-A § 2 и § 4) — значения трёх колонок `trial_jobs`, которые пишет приём (зона В) в своей транзакции:
// `created_by_staff_id`, `source_channel`, `api_key_id`. Агент своего баланса не имеет: резерв всегда на `partnerId` компании.

import type { Actor } from "@/lib/access/actor";

export type JobAuthor = { partnerId: string; staffId: number | null; channel: "try" | "lk" | "api"; keyId: string | null };

/** Канал задаёт вызывающий маршрут (/try — `try`, загрузка в кабинете — `lk`, ручка API — `api`). Ключ компании — `staffId` null; номер ключа — только у `api`. */
export function jobAuthor(a: Pick<Actor, "partnerId" | "staffId" | "keyId">, channel: JobAuthor["channel"]): JobAuthor {
  return { partnerId: a.partnerId, staffId: a.staffId, channel, keyId: channel === "api" ? a.keyId : null };
}
