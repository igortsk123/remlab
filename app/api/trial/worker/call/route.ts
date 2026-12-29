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
  z.object({ op: z.literal("event"), id, kind: z.enum(["request_sent", "answer_received"]), detail: z.record(z.string(), z.unknown()).optional() }),
  z.object({
    op: z.literal("close"), id, ok: z.boolean(), errorCode: z.string().max(40).optional(), usd: z.number().nonnegative().max(1000).optional(),
    tokensIn: z.number().int().nonnegative().optional(), tokensOut: z.number().int().nonnegative().optional(), requestSent: z.boolean().optional(),
  }),
]);

export async function POST(req: Request): Promise<Response> {
  const denied = workerGuard(req);
  if (denied) return denied;
  const b = await parseBody(req, body);
  if (b instanceof Response) return b;
  if (b.op === "open") {
    const r = await openCall({ id: b.id, jobId: b.jobId, workerId: b.workerId, key: b.key, phase: b.phase, path: b.path, reason: b.reason, transition: b.transition, attempt: b.attempt, leaseToken: b.leaseToken });
    return r.ok ? trialJson({ ok: true, again: r.again }) : trialJson({ ok: false, code: r.code }, r.code === "lease_lost" ? 409 : 200);
  }
  if (b.op === "event") {
    const r = await callEvent(b.id, b.kind, b.detail);
    return r.ok ? trialJson({ ok: true }) : fail(404, "no_call");
  }
  const r = await closeCall(b.id, { ok: b.ok, errorCode: b.errorCode, usd: b.usd, tokensIn: b.tokensIn, tokensOut: b.tokensOut, requestSent: b.requestSent });
  return r.state === "unknown" ? fail(404, "no_call") : trialJson({ ok: true, state: r.state });
}
