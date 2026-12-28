// Ответ на ошибку «Начислений» (оплата, корректировка, доступ) — общий для ручек «Админа»; в файле ручки лишних экспортов быть не должно.

import { NO_STORE } from "@/lib/admin/http";
import type { NachFail } from "@/lib/admin/nachisleniya";

const STATUS: Record<NachFail["error"], number> = {
  not_found: 404, invoice_not_found: 404, invoice_used: 409, bad_date: 400, bad_pay_no: 400, bad_qty: 400, bad_reason: 400, below_zero: 409, bad_state: 400, daily_limit: 409,
};

export const nachFail = (f: NachFail): Response =>
  Response.json({ error: f.error, ...(f.used !== undefined ? { used: f.used } : {}), ...(f.max !== undefined ? { max: f.max } : {}) }, { status: STATUS[f.error], headers: NO_STORE });
