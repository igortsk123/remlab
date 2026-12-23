// Контракт API партнёров v1 (план `.memory_bank/plans/partner-api-01.md` v4 § «Ручки v1»). Наружу — только эти поля: закрытый список
// (план § «Защита»: никаких следов способа — ни версий промптов, ни моделей, ни времени шагов, ни сырого ответа).
// Ступень 1 (первый тестовый партнёр): статусы queued | running | ready | failed | expired; review/building — ступень 2 (окна, К3/К8).

import { z } from "zod";
import { trialErrorCode } from "@/contracts/trial";

/** externalRef партнёра — непрозрачный номер, без ПДн (план § «Ручки v1» п. 1). */
export const EXTERNAL_REF_RE = /^[A-Za-z0-9_-]{1,64}$/;

export const partnerPlanStatus = z.enum(["queued", "running", "ready", "failed", "expired"]);
export type PartnerPlanStatus = z.infer<typeof partnerPlanStatus>;

/** Ошибки задания наружу: закрытый список /try (`trialErrorCode`) без внутренних подробностей. */
export const partnerPlanError = trialErrorCode;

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
