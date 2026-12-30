import { z } from "zod";
import { workerGuard } from "@/lib/trial/auth";
import { fail, parseBody, trialJson } from "@/lib/trial/http";
import { callEvent, closeCall, openCall } from "@/lib/trial/read-calls";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

// Z195-Э2: общий учёт вызовов чтения (open → event → close). Решает сервер: `open` отвечает, можно ли звать API (аренда своя, потолок переходов, один открытый запрос);
// без ответа «ok» платный вызов не идёт. Токен воркера — как у claim/heartbeat. Тело не несёт ни ключей, ни текста листа: только номера, коды, числа.
const id = z.string().min(1).max(64).regex(/^[A-Za-z0-9_-]+$/);
const body = z.discriminatedUnion("op", [
  z.object({
    op: z.literal("open"), id, jobId: z.string().min(1).max(64), workerId: z.string().max(64).default(""), key: z.string().max(128).default(""), phase: z.string().max(40).default(""),
    path: z.enum(["api", "subscription"]), reason: z.string().max(300).default(""), transition: z.boolean(), attempt: z.number().int().nonnegative(), leaseToken: z.string().min(16).max(64),
  }),
  z.object({ op: z.literal("event"), id, kind: z.enum(["request_sent", "answer_received"]), detail: z.record(z.string(), z.unknown()).optional(), leaseToken: z.string().min(16).max(64).optional() }),
  z.object({
    op: z.literal("close"), id, ok: z.boolean(), errorCode: z.string().max(40).optional(), usd: z.number().nonnegative().max(1000).optional(),
    tokensIn: z.number().int().nonnegative().optional(), tokensOut: z.number().int().nonnegative().optional(), requestSent: z.boolean().optional(), account: z.string().regex(/^[A-Za-z0-9_.-]{1,40}$/).optional(), leaseToken: z.string().min(16).max(64).optional(),
  }),
]);

export async function POST(req: Request): Promise<Response> {
  // Токен воркера — как у claim/heartbeat. Без него — по токену АРЕНДЫ задания (агент в очищенном окружении `opus_agent.clean_env` токена воркера не видит и не должен): open проверяет аренду сам,
  // event/close — что вызов открыт под этим же токеном. Ручка не закрыта вовсе (503) — отказ всем.
  const denied = workerGuard(req);
  if (denied?.status === 503) return denied;
  const b = await parseBody(req, body);
  if (b instanceof Response) return denied ?? b;
  const byLease = denied !== null;
  if (byLease && b.op !== "open" && !b.leaseToken) return denied;
  if (b.op === "open") {
    const r = await openCall({ id: b.id, jobId: b.jobId, workerId: b.workerId, key: b.key, phase: b.phase, path: b.path, reason: b.reason, transition: b.transition, attempt: b.attempt, leaseToken: b.leaseToken });
    return r.ok ? trialJson({ ok: true, again: r.again }) : trialJson({ ok: false, code: r.code }, r.code === "lease_lost" ? 409 : 200);
  }
  if (b.op === "event") {
    const r = await callEvent(b.id, b.kind, b.detail, undefined, byLease ? b.leaseToken : undefined);
    return r.ok ? trialJson({ ok: true }) : byLease ? denied! : fail(404, "no_call");
  }
  const r = await closeCall(b.id, { ok: b.ok, errorCode: b.errorCode, usd: b.usd, tokensIn: b.tokensIn, tokensOut: b.tokensOut, requestSent: b.requestSent, account: b.account }, undefined, byLease ? b.leaseToken : undefined);
  return r.state === "unknown" ? (byLease ? denied! : fail(404, "no_call")) : trialJson({ ok: true, state: r.state });
}
