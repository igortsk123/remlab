// Коды отказов договора партнёра → HTTP-ответ (Z179). Отдельно от `lib/admin/http.ts`: там зона a3 (Z177), здесь — свой файл.

import { NO_STORE } from "@/lib/admin/http";
import type { DogovorError } from "@/lib/partner/dogovor-repo";

const STATUS: Record<DogovorError, number> = {
  not_found: 404, scan_not_found: 404, bad_file: 400, bad_type: 415, too_big: 413, bad_pole: 400, pole_problema: 409,
  nuzhno_podtverzhdenie: 409, not_proposed: 409, no_file: 404, rate_partner: 429, rate_all: 429,
};

export const dogovorFail = (error: DogovorError): Response => Response.json({ error }, { status: STATUS[error], headers: NO_STORE });
