// Загрузка планировки из кабинета партнёра (кнопка «Загрузить планировку» на «Заданиях», макет r7 № 1): тот же приём, что у API (`POST /api/partner/v1/plans`) —
// тот же файл (JPEG/PNG/WebP/PDF до 15 МБ, тип по содержимому), срез метаданных, не больше двух загрузок разом, списание из того же пакета, тот же конвейер /try.
// Z177: приём один на три входа — `lib/partner-api/prinyat.ts`; тут только кабинетный вид ответа. Компания и пределы — из `Actor` зоны А (`actor.partner`), автор — `actor.staffId`.
// Свой номер задания партнёр не вводит: система ставит `lk-<номер отправки формы>` (`clientRef`; нет его — `lk-<номер задания>`; в «Заданиях» его можно заменить на свой — «Изменить номер»).
// Повтор той же отправки — то же задание (200), второго резерва нет. Остаток числом — только администратору; агенту — «можно / пакет кончился» (`available`).

import { companyOf, type Actor } from "@/lib/access/actor";
import { prinyatZadanie } from "@/lib/partner-api/prinyat";
import { shortId } from "@/lib/lk/plans-view";

export type CabinetUpload = { status: number; body: Record<string, unknown>; retryAfter?: number };

const fail = (status: number, error: string, retryAfter?: number): CabinetUpload => ({ status, body: { error }, retryAfter });

/** `who` — вошедший (`Actor`); id компании строкой — для серверных вызовов без сессии (тесты, обслуживание): тогда автор — `staffId`, роль — администратор. */
export async function cabinetUpload(req: Request, who: Actor | string, staffId: number | null = null): Promise<CabinetUpload> {
  const actor = typeof who === "string" ? null : who;
  const partner = actor ? actor.partner : await companyOf(who as string);
  if (!partner) return fail(401, "unauthorized");
  const author = actor ? actor.staffId : staffId;
  const seeBalance = !actor || actor.role === "admin" || actor.role === "company_key";
  const a = await prinyatZadanie(req, { partner, author: { staffId: author, channel: "lk", keyId: null } });
  switch (a.kind) {
    case "new": return { status: 201, body: { id: a.id, short: shortId(a.id), status: "queued", remaining: seeBalance ? a.remaining : null, ...(seeBalance ? {} : { available: a.remaining > 0 }) } };
    case "same": return { status: 200, body: { id: a.id, short: shortId(a.id), status: "queued", remaining: null } };
    case "bad_file": return fail(a.status, a.error);
    case "refuse":
      switch (a.why) {
        case "limit_exhausted": return fail(402, "limit_exhausted");
        case "stopped": return fail(403, "company_stopped");
        case "busy": return fail(503, "busy", 120);
        case "queue_full": return fail(429, "queue_full", a.retryAfter);
        case "too_many_uploads": return fail(429, "too_many_uploads", a.retryAfter);
        case "keys_not_configured": return fail(503, "keys_not_configured");
        case "not_migrated": return fail(503, "not_migrated");
        case "ref_conflict": return fail(409, "ref_conflict");        // тот же номер отправки, но другой файл
        default: return fail(500, "internal");
      }
    default: return fail(500, "internal");
  }
}
