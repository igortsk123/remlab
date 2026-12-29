// «Админ → Счета → Выставить счёт» (Z177-n49, ❓1 владельца «да»). Только владелец, вошедший в «Админ»; иначе «нет такой» (404), как у соседних `/api/admin/scheta`.
//  GET  — партнёры для окна: договор («Договор № … от …» или null), данные покупателя из карточки, открытый неоплаченный счёт (его заменит новый).
//  POST `{ partnerId, qty, name, inn, kpp? }` — тот же счёт, что «Пополнить» у партнёра (ядро `issueTopup` в `lib/lk/limit.ts`): цена по ступени считает сервер,
//       повтор за TOPUP_REPLAY_SEC — тот же счёт, номер из одной очереди. Чужой Origin — 403; частота — 5 счетов за 10 минут на партнёра (как `/api/lk/limit/request`).
// Ошибки: 400 `bad_partner` / `bad_qty` / `bad_name` / `bad_inn` / `bad_kpp`, 404 `not_found`, 409 `no_contract`, 429 `rate`.

import { adminActorOfRequest, isAdminRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { guard } from "@/lib/ratelimit/http";
import { checkLimits } from "@/lib/ratelimit";
import { NO_STORE, notFound, readJson, serverError } from "@/lib/admin/http";
import { adminIssueTopup, issueOptions, isQty } from "@/lib/lk/limit";
import { checkBuyer } from "@/lib/lk/buyer";

export const dynamic = "force-dynamic";

const err = (error: string, status: number, extra?: Record<string, string>): Response => Response.json({ error }, { status, headers: { ...NO_STORE, ...extra } });

export async function GET(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  const limited = await guard(req, "admin");
  if (limited) return limited;
  try {
    return Response.json({ partners: await issueOptions() }, { headers: NO_STORE });
  } catch {
    return serverError();
  }
}

export async function POST(req: Request): Promise<Response> {
  if (!(await isAdminRequest(req))) return notFound();
  if (foreignOrigin(req)) return err("forbidden", 403);
  const limited = await guard(req, "admin");
  if (limited) return limited;
  const b = await readJson(req);
  const partnerId = typeof b?.partnerId === "string" ? b.partnerId.trim() : "";
  if (!b || !partnerId || partnerId.length > 200) return err("bad_partner", 400);
  if (!isQty(b.qty)) return err("bad_qty", 400);   // кривое число — отказ без счёта попыток
  const buyer = checkBuyer(b);
  if (!buyer.ok) return err(buyer.error, 400);
  try {
    const rate = await checkLimits({ paid: false, rules: [{ key: `admin-topup:${partnerId}`, limit: 5, windowSec: 600 }] });
    if (!rate.ok) return err("rate", 429, { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
    const r = await adminIssueTopup(partnerId, adminActorOfRequest(req), b.qty, b);
    if (!r.ok) return err(r.error, r.error === "not_found" ? 404 : r.error === "no_contract" ? 409 : 400);
    return Response.json({ ok: true, id: r.id, nomer: r.nomer, qty: r.qty, sum: r.sum, unit: r.unit, ...(r.replayed ? { replayed: true } : {}) }, { headers: NO_STORE });
  } catch {
    return serverError();
  }
}
