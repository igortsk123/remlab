// Контракт API партнёров v1 (план `.memory_bank/plans/partner-api-01.md` v4 § «Ручки v1»). Наружу — только эти поля: закрытый список
// (план § «Защита»: никаких следов способа — ни версий промптов, ни моделей, ни времени шагов, ни сырого ответа).
// Ступень 1 (первый тестовый партнёр): статусы queued | running | ready | failed | expired; review/building — ступень 2 (окна, К3/К8).

import { z } from "zod";

/** externalRef партнёра — непрозрачный номер, без ПДн (план § «Ручки v1» п. 1). */
export const EXTERNAL_REF_RE = /^[A-Za-z0-9_-]{1,64}$/;

export const partnerPlanStatus = z.enum(["queued", "running", "ready", "failed", "expired"]);
export type PartnerPlanStatus = z.infer<typeof partnerPlanStatus>;

/** Ошибки задания наружу — свой закрытый список партнёра: что не так с файлом и «не успели»; любой наш сбой (бюджет, чтение листа, конвейер,
 *  аренда, зависание) — один `internal`, без названий внутренних шагов (директор 23.12: `vlm_error` партнёру не показываем; список /try не трогаем). */
export const partnerPlanError = z.enum(["not_plan", "no_plan", "unsupported", "pdf_unreadable", "too_large", "timeout", "read_timeout", "internal"]);

export const partnerPlanView = z.object({
  id: z.string(),
  externalRef: z.string(),
  status: partnerPlanStatus,
  error: partnerPlanError.nullable(),
  createdAt: z.string(),
  finishedAt: z.string().nullable(),
  expiresAt: z.string().nullable(),
}).strict();
export type PartnerPlanView = z.infer<typeof partnerPlanView>;

export const partnerLimitView = z.object({
  mode: z.enum(["test", "live"]),
  remaining: z.number().int(),
  total: z.number().int(),
  reserved: z.number().int(),
}).strict();
export type PartnerLimitView = z.infer<typeof partnerLimitView>;

// ── чертёж (П3, план § «Ручки v1» п. 3): мм, округление до 10 мм, номера непрозрачные; `lib/partner-api/vector.ts` ──
const mmInt = z.number().int();
const mmPt = z.tuple([mmInt, mmInt]);
const vecId = (p: string) => z.string().regex(new RegExp(`^${p}_[A-Za-z0-9_-]{12}$`));

export const partnerVectorWall = z.object({
  id: vecId("w"), a: mmPt, b: mmPt, thickness: mmInt.positive(), exterior: z.boolean(),
}).strict();
export const partnerVectorOpening = z.object({
  id: vecId("o"),
  type: z.enum(["door", "window", "opening"]),
  center: mmPt,
  width: mmInt.positive(),
  exterior: z.boolean(),
  leaves: z.union([z.literal(1), z.literal(2)]),
  /** стена проёма (null — центр дальше 60 см от любой оси) */
  wall: vecId("w").nullable(),
  /** сторона открывания двери: `toward` — единичный вектор, куда уходит створка (y вниз), `hinge` — петля; null — не знаем */
  swing: z.object({ toward: z.tuple([z.number(), z.number()]), hinge: mmPt.nullable() }).strict().nullable(),
}).strict();
export const partnerVectorRoom = z.object({
  id: vecId("r"),
  name: z.string().max(80),
  type: z.enum(["living", "bedroom", "kitchen", "bathroom", "hall", "outdoor", "other"]),
  contour: z.array(mmPt).min(3),
  areaM2: z.number().nonnegative(),
  /** площадь примерная (на листе не напечатана) */
  areaApprox: z.boolean(),
}).strict();
export const partnerVector = z.object({
  planId: z.string(),
  externalRef: z.string(),
  vectorVersion: z.number().int().nonnegative(),
  units: z.literal("mm"),
  floors: z.array(z.object({
    id: vecId("f"),
    title: z.string().max(120),
    walls: z.array(partnerVectorWall),
    openings: z.array(partnerVectorOpening),
    rooms: z.array(partnerVectorRoom),
  }).strict()).min(1),
}).strict();
export type PartnerVector = z.infer<typeof partnerVector>;

/** Ответ на приём: новый заказ (`201`) или тот же по повтору номера (`200`). */
export const partnerAcceptView = z.object({
  id: z.string(),
  externalRef: z.string(),
  status: partnerPlanStatus,
  remaining: z.number().int().nullable(),
}).strict();

/** Ошибки ручек — закрытый список (код и человеческая фраза; фраза — по-русски, как в документе v1). */
export const PARTNER_API_ERRORS = {
  unauthorized: "нужен ключ API: заголовок Authorization: Bearer <ключ>",
  not_found: "нет такой планировки",
  bad_ref: "externalRef: латиница, цифры, _ и -, до 64 знаков",
  ref_conflict: "этот externalRef уже занят другой планировкой",
  limit_exhausted: "лимит истёк",
  busy: "очередь партнёров полна, повторите позже",
  stopped: "доступ партнёра остановлен",
  not_ready: "чертежа ещё нет: планировка не готова (статус — GET /plans/{id})",
  // приём файла (`lib/trial/upload.ts`) — те же коды, что у /try, с фразой (П4: раньше уходил голый код без фразы)
  multipart_required: "нужен multipart/form-data: поля file и externalRef",
  no_file: "нет файла: поле file",
  one_file_only: "один файл на планировку",
  unsupported_type: "файл — JPEG, PNG, WebP или PDF",
  heic_unreadable: "HEIC не читается: пришлите JPEG или PNG",
  file_damaged: "файл повреждён или устроен непривычно — свойства файла (EXIF, метаданные PDF) не срезать; пересохраните его и пришлите снова",
  too_large: "файл больше 15 МБ",
  listing_too_long: "listing: не длиннее 5000 знаков",
  upload_aborted: "загрузка оборвалась, повторите",
  too_many_uploads: "уже идут две загрузки этого партнёра — дождитесь их конца (Retry-After)",
  bad_format: "format: json или svg",
  // проба связи (П5)
  bad_size: "проба: mb — 1 или 15; тело — от 1 байта до 15 МБ",
  too_many_probes: "уже идут две пробы этого партнёра — дождитесь их конца (Retry-After)",
  no_webhook: "адрес для сообщений не задан — его задаёт remont-lab при подключении",
  internal: "внутренняя ошибка, повторите позже",
} as const;
export type PartnerApiError = keyof typeof PARTNER_API_ERRORS;

/** Статус задания /try → статус партнёру. «done» на ступени 1 — готов чертёж (вектор — П3); «cancelled» — как «failed». */
export function partnerStatus(trialStatus: string): PartnerPlanStatus {
  switch (trialStatus) {
    case "queued": return "queued";
    case "running": return "running";
    case "done": return "ready";
    case "expired": return "expired";
    default: return "failed";
  }
}

/** Код ошибки задания → наружу: только из закрытого списка, остальное — `internal`; у не-упавшего — null. */
export function partnerError(status: PartnerPlanStatus, code: string | null): z.infer<typeof partnerPlanError> | null {
  if (status !== "failed") return null;
  const p = partnerPlanError.safeParse(code);
  return p.success ? p.data : "internal";
}
