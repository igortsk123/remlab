// Z177-n59ж (владелец TG 872, ❓531): допуск к ручке «отметка владельца» POST /api/admin/magaziny/[mid]/tovary/[id]/otmetka — ТОЛЬКО роль владельца.
// Остальные (сотрудник «Админ», партнёр, не вошедший) получают «нет такой» (404), как у колонки «Наш канал»: ручку нельзя нащупать, а лимит запросов они не едят.
// Роль владельца — `lib/admin/owner.ts` (`ADMIN_OWNER_PHONES`, подмножество `ADMIN_PHONES`); вход проверяется живой (cookie + список отозванных), как у остальных ручек «Админ».
// Частота — `guard(req, "adminOtmetka")` (число — `lib/admin/porogi.json`, `otmetkaPerMin`): избыток — 429 с Retry-After, запись не доходит.
// Что и в какое хранилище писать (приёмка мешей, a5) — не здесь: запись идёт через `ProverkaStore` (`proverka.ts`), а «кто/когда» ставит обработчик из маски телефона владельца.

import { notFound } from "@/lib/admin/http";
import { isOwnerRequest } from "@/lib/admin/owner";
import { isAdminRequest } from "@/lib/admin/session";
import { guard } from "@/lib/ratelimit/http";

export type OtmetkaDopuskDeps = {
  /** Вход «Админ» живой; по умолчанию настоящая проверка (cookie + отозванные входы). Тесты без базы подставляют свою. */
  isAdmin?: (req: Request) => Promise<boolean>;
  /** Вошедший — владелец; по умолчанию `isOwnerRequest` (маска из подписанной cookie ↔ `ADMIN_OWNER_PHONES`). */
  isOwner?: (req: Request) => boolean;
  /** Ограничение частоты: `null` — можно, иначе готовый ответ 429/503; по умолчанию `guard(req, "adminOtmetka")`. */
  limit?: (req: Request) => Promise<Response | null>;
};

/** `null` — владелец, в пределах частоты: запись можно делать. Иначе готовый ответ: 404 не владельцу, 429 при частоте выше предела. */
export async function otmetkaDopusk(req: Request, d: OtmetkaDopuskDeps = {}): Promise<Response | null> {
  if (!(await (d.isAdmin ?? isAdminRequest)(req))) return notFound();
  if (!(d.isOwner ?? ((r: Request) => isOwnerRequest(r)))(req)) return notFound();
  return (d.limit ?? ((r: Request) => guard(r, "adminOtmetka")))(req);
}
