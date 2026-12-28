import { foreignOrigin } from "@/lib/http/origin";
import { actorFromRequest } from "@/lib/access/actor";
import { can } from "@/lib/access/roles";
import { prinyatZadanie } from "@/lib/partner-api/prinyat";
import { TRY_LOGIN_URL, TRY_RATE, tryLoginOn } from "@/lib/partner-api/try-login";
import { checkLimits } from "@/lib/ratelimit";
import { guard } from "@/lib/ratelimit/http";
import { randomJobId } from "@/lib/token";
import { trialDir } from "@/lib/trial/config";
import { visitorSeen } from "@/lib/trial/access-log";
import { newEditKey } from "@/lib/trial/edit-key";
import { sealEditKey } from "@/lib/trial/key-box";
import { fail, trialJson } from "@/lib/trial/http";
import { isMachineByKey, isOwnMachine } from "@/lib/trial/own-key";
import { admissionPrecheck, commitUpload, type Admission } from "@/lib/trial/repo-create";
import { receiveUpload } from "@/lib/trial/upload";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const REFUSE: Record<Exclude<Admission, "ok">, () => Response> = {
  busy: () => fail(503, "busy", { "Retry-After": "120" }),
  daily_cap: () => fail(429, "daily_cap", { "Retry-After": "3600" }),
};

// /try за входом (`TRY_LOGIN=1`, Z177): задание принимает общий приём (`lib/partner-api/prinyat.ts`) — компания, автор, один резерв, ключ правки для зоны Г.
// Права: администратор компании — может; бухгалтер — 403 (пакет не расходует). Агент — с зоной А. Остаток числом видит только администратор (агенту — `available`).
const needLogin = (): Response => trialJson({ ok: false, error: "login_required", loginUrl: TRY_LOGIN_URL }, 401);

async function uploadWithLogin(req: Request): Promise<Response> {
  const p = await actorFromRequest(req);
  if (!p) return needLogin();
  if (p.readOnly) return fail(403, "company_stopped");               // Р2: вошёл, но компания остановлена — не «войдите», а отказ
  if (!can(p, "plans.create.try")) return fail(403, "forbidden_perm");   // бухгалтер, агент без флага «/try» — нельзя (права из базы на каждом запросе)
  const rate = await checkLimits({ paid: false, rules: [{ key: `try-upload:${p.partnerId}`, limit: TRY_RATE.limit, windowSec: TRY_RATE.windowSec }] });
  if (!rate.ok) return fail(429, "rate", { "Retry-After": String(Math.max(1, rate.retryAfterSec ?? 60)) });
  const a = await prinyatZadanie(req, { partner: p.partner, author: { staffId: p.staffId, channel: "try", keyId: null } });
  const seeBalance = p.role === "admin";
  switch (a.kind) {
    case "new":
      // ключ правки — ЕДИНСТВЕННЫЙ раз наружу, как у обычного /try; дальше — `GET /try/<id>/open` по сессии (зона Г)
      return trialJson({ ok: true, id: a.id, url: `/try/${a.id}?k=${a.editKey}`, editKey: a.editKey, channel: "try", available: a.remaining > 0, ...(seeBalance ? { remaining: a.remaining } : {}) }, 201);
    case "same":
      return trialJson({ ok: true, id: a.id, url: `/try/${a.id}/open`, channel: "try", same: true }, 200);   // повтор отправки: ключ уже отдан первый раз, вход — по сессии
    case "bad_file": return fail(a.status, a.error);
    case "internal": return fail(500, "internal");
    case "refuse":
      switch (a.why) {
        case "limit_exhausted": return trialJson({ ok: false, error: "limit_exhausted", available: false }, 402);
        case "stopped": return fail(403, "company_stopped");   // Р2: вошёл, но компания остановлена — не «войдите», а отказ
        case "busy": return fail(503, "busy", { "Retry-After": "120" });
        case "queue_full": return fail(429, "queue_full", { "Retry-After": "60" });
        case "too_many_uploads": return fail(429, "too_many_uploads", { "Retry-After": String(a.retryAfter ?? 15) });
        case "keys_not_configured": return fail(503, "keys_not_configured");
        case "not_migrated": return fail(503, "not_migrated");
        case "ref_conflict": return fail(409, "ref_conflict");
        default: return fail(500, "internal");
      }
  }
}

// Загрузка плана для пробы (план agent-trial-01, T-A): multipart `file` (JPEG/PNG/WebP/PDF ≤ 15 МБ), `listing` (текст
// объявления ≤ 5000), `consent=yes`. Email НЕ принимаем до T9 (минимизация ПДн). Лимит частоты и заполненность очереди —
// ДО чтения тела; тело — потоком на диск (`lib/trial/upload.ts`); окончательный допуск — под замком при записи.
// Наши машины (верный `x-trial-own-key`, `lib/trial/own-key.ts`) не упираются ни в лимит адреса, ни в суточный потолок сайта.
export async function POST(req: Request): Promise<Response> {
  if (foreignOrigin(req)) return fail(403, "forbidden");
  const own = isOwnMachine(req.headers);
  if (!own && tryLoginOn()) return uploadWithLogin(req);               // Z177: /try за входом партнёра; наши машины и выключенный переключатель — путь ниже, как раньше
  const limited = own ? null : await guard(req, "trialUpload");
  if (limited) return limited;
  const pre = await admissionPrecheck(process.env, own);
  if (pre !== "ok") return REFUSE[pre]();
  const id = randomJobId();                          // первый знак — буква/цифра: номер идёт стадиям Python аргументом и папкой (`lib/token.ts`)
  const dir = trialDir();
  const up = await receiveUpload(req, dir, id);
  if (!up.ok) return fail(up.status, up.error);
  const edit = newEditKey();
  let verdict: Admission;
  try {
    // для админа (T-20261223-admin-klyuchi): ключ — шифром (нет TRIAL_KEY_SECRET — null), IP и браузер — в журнал (только TRIAL_ACCESS_LOG=1); ответ тот же
    verdict = await commitUpload(up, id, dir, process.env, edit.hash, own, isMachineByKey(req.headers),
      { editKeyEnc: sealEditKey(id, edit.key), seen: visitorSeen(req.headers) });
  } catch {
    return fail(500, "internal");
  }
  if (verdict !== "ok") return REFUSE[verdict]();
  // ключ правки — ЕДИНСТВЕННЫЙ раз наружу: в ответе загрузки и в ссылке агента (`?k=`); дальше его знает только ссылка
  return trialJson({ ok: true, id, url: `/try/${id}?k=${edit.key}`, editKey: edit.key }, 201);
}
