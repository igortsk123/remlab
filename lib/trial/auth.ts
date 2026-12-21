// Доступ воркера DEV к ручкам `/api/trial/worker/*` — по образцу `lib/mesh-review/auth.ts:machineOk`, но fail-closed
// явно: нет токенов в env → 503 (ручки закрыты, а не «пускаем всех»); неверный Bearer → 401.
//
// Z101 (блокер Astra Г5, «обход замка вторым воркером»): один общий токен `TRIAL_WORKER_TOKEN` давал задания КАЖДОМУ, кто его знает и
// запустил свой воркер (`tools/floorplan/worker.py` берёт адрес и токен из окружения). Теперь токен можно привязать к одному экземпляру:
//   • `TRIAL_WORKER_TOKENS` = `имя=sha256(токен)`, через запятую. Имя — это `workerId` службы (например `dev-pakardev`), на сервере лежит
//     только хеш. Именной токен принимается ТОЛЬКО с тем же `workerId` в заявке (claim, photos/claim) — чужой id → 403 `worker_id_mismatch`.
//   • Как только `TRIAL_WORKER_TOKENS` непуст, прежний общий `TRIAL_WORKER_TOKEN` перестаёт действовать (→ 401) — «старый токен → отказ».
//     Для плавного перехода можно временно оставить его включённым: `TRIAL_WORKER_LEGACY=1`.
//   • `TRIAL_WORKER_SINGLE=1` — один живой экземпляр на `workerId`: заявка несёт случайный `instance` процесса; пока опрашивает другой
//     экземпляр того же id (опрос свежее `TRIAL_WORKER_INSTANCE_SEC`, 60 с), второй получает 409 `worker_instance_conflict`
//     (`repo-worker.ts:touchWorkerSingle`; нужна колонка `trial_workers.instance`, `db/init/065-trial-workers-instance.sql`).
//   • Автофото тура — ДРУГАЯ служба (`tools/ops/tour-auto-photos.mjs`, постоянный id вида `dev-<машина>-photos`, а не PID) и свой секрет:
//     `TRIAL_PHOTO_TOKENS` (тот же вид `имя=sha256`). Непусто → ручки `/api/trial/worker/photos/*` принимают ТОЛЬКО эти токены (токен воркера
//     заданий там — 401), а токен съёмщика не открывает ручки воркера заданий (claim, result, …); тур и заказ кадра открывают оба. Пусто — как раньше.
//     При `TRIAL_WORKER_SINGLE=1` `photos/claim` тоже держит один живой запуск на id (пока партия id под живой арендой — 409).
// Ничего не задано — всё как раньше (один общий токен). Хеш токена: `tools/ops/worker-token-new.sh <имя> <файл> [photos]`.

import { createHash } from "node:crypto";
import { NextResponse } from "next/server";
import { safeEqual } from "@/lib/safe-equal";
import { TRIAL_HEADERS } from "@/lib/trial/config";

export type WorkerAuth = "ok" | "unconfigured" | "denied";
export type WorkerIdent = { auth: WorkerAuth; /** имя именного токена (= `workerId`), у общего — null */ name: string | null };
/** Чей токен принимаем: `worker` — служба заданий (по умолчанию); `photos` — съёмщик автофото (ручки `photos/*`); `any` — любой из двух (тур, заказ кадра). */
export type WorkerScope = "worker" | "photos" | "any";
type Env = Record<string, string | undefined>;

const NAME = /^[A-Za-z0-9_.:-]{1,64}$/;
const HASH = /^[0-9a-f]{64}$/;

export const workerTokenHash = (token: string): string => createHash("sha256").update(token).digest("hex");

/** `имя=хеш,имя=хеш` → список; битые записи пропускаются (не открывают ничего). `key` — переменная: `TRIAL_WORKER_TOKENS` или `TRIAL_PHOTO_TOKENS`. */
export function workerTokens(env: Env = process.env, key: "TRIAL_WORKER_TOKENS" | "TRIAL_PHOTO_TOKENS" = "TRIAL_WORKER_TOKENS"): { name: string; hash: string }[] {
  const out: { name: string; hash: string }[] = [];
  for (const part of (env[key] ?? "").split(",")) {
    const [name, hash] = part.trim().split("=");
    if (name && hash && NAME.test(name) && HASH.test(hash.toLowerCase())) out.push({ name, hash: hash.toLowerCase() });
  }
  return out;
}

export function workerIdent(h: Headers, env: Env = process.env, scope: WorkerScope = "worker"): WorkerIdent {
  if (scope === "any") {
    const a = workerIdent(h, env, "worker"), b = workerIdent(h, env, "photos");
    return a.auth === "ok" ? a : b.auth === "ok" ? b : a.auth === "unconfigured" ? b : a;
  }
  // Ручки съёмщика при заданном TRIAL_PHOTO_TOKENS — только его токены; иначе (и для всех прочих ручек) — токены службы заданий, как раньше.
  const key = scope === "photos" && (env.TRIAL_PHOTO_TOKENS ?? "").trim() !== "" ? "TRIAL_PHOTO_TOKENS" : "TRIAL_WORKER_TOKENS";
  const named = workerTokens(env, key);
  const wanted = (env[key] ?? "").trim() !== "";                             // задано, пусть и с опечаткой: общий токен молча не оживает
  const legacy = env.TRIAL_WORKER_TOKEN && (!wanted || env.TRIAL_WORKER_LEGACY === "1") ? env.TRIAL_WORKER_TOKEN : "";
  if (named.length === 0 && !legacy) return { auth: "unconfigured", name: null };
  const auth = h.get("authorization") ?? "";
  const given = auth.startsWith("Bearer ") ? auth.slice(7) : "";
  if (!given) return { auth: "denied", name: null };
  const gh = workerTokenHash(given);
  let name: string | null = null;
  for (const t of named) if (safeEqual(gh, t.hash)) name = t.name;          // без раннего выхода: время не зависит от места совпадения
  if (name) return { auth: "ok", name };
  return legacy && safeEqual(given, legacy) ? { auth: "ok", name: null } : { auth: "denied", name: null };
}

export function workerAuth(h: Headers, env: Env = process.env, scope: WorkerScope = "worker"): WorkerAuth {
  return workerIdent(h, env, scope).auth;
}

const refuse = (error: string, status: number): Response => NextResponse.json({ ok: false, error }, { status, headers: TRIAL_HEADERS });

/** `null` — можно продолжать; иначе готовый ответ 503/401. */
export function workerGuard(req: Request, scope: WorkerScope = "worker"): Response | null {
  const a = workerAuth(req.headers, process.env, scope);
  if (a === "ok") return null;
  return refuse(a === "unconfigured" ? "worker_api_closed" : "unauthorized", a === "unconfigured" ? 503 : 401);
}

/** После `workerGuard`, там где в заявке есть `workerId`: именной токен действует только для своего id. `null` — можно. */
export function workerBound(req: Request, workerId: string, env: Env = process.env, scope: WorkerScope = "worker"): Response | null {
  const { name } = workerIdent(req.headers, env, scope);
  return name !== null && name !== workerId ? refuse("worker_id_mismatch", 403) : null;
}

/** Один живой экземпляр на `workerId` (`TRIAL_WORKER_SINGLE=1`). */
export const workerSingleOn = (env: Env = process.env): boolean => env.TRIAL_WORKER_SINGLE === "1";
export const workerInstanceSec = (env: Env = process.env): number => {
  const n = Number(env.TRIAL_WORKER_INSTANCE_SEC);
  return Number.isFinite(n) && n >= 5 ? Math.min(Math.floor(n), 3600) : 60;
};
export const workerInstanceConflict = (): Response => refuse("worker_instance_conflict", 409);
export const workerBatchHeld = (): Response => refuse("worker_batch_held", 409);   // тот же запуск просит вторую партию, не сдав первую
export const workerInstanceRequired = (): Response => refuse("worker_instance_required", 403);
