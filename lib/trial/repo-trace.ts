// Запись шагов задания /try в базу (план try-skvoznoy-02, С1; разведка try-S1 п.5): воркер в конце задания или при сбое присылает шаги вызовов моделей
// (`tools/floorplan/try_trace.py`) → прогон `generation_runs` (pipeline_id `try-etazhi`, meta.trial_job_id) + `generation_steps` (шаг = вызов),
// номер прогона — в `trial_jobs.trace_seq` (страница Э4: `traceRunId`, `/trace N`). Аренда — та же; повтор той же аренды даёт тот же прогон.

import { createHash, randomUUID } from "node:crypto";
import { sql } from "drizzle-orm";
import type { TrialWorkerTraceIn } from "@/contracts/trial";
import { getPipeline } from "@/lib/pipelines/registry";
import { traceStore } from "@/lib/trace/store";
import { fence } from "@/lib/trial/repo-worker";
import { rows } from "@/lib/trial/sql";
import { scrubParams, scrubText } from "@/lib/trial/trace-scrub";

export const TRY_PIPELINE = "try-etazhi";
export type TraceAck = { ok: true; seq: number; repeated: boolean } | { ok: false; status: number; error: string };

const leaseMark = (token: string) => createHash("sha256").update(token, "utf8").digest("hex").slice(0, 16);

export async function acceptWorkerTrace(inp: TrialWorkerTraceIn): Promise<TraceAck> {
  const [held] = await rows<{ id: string }>(sql`select id from trial_jobs where ${fence(inp)}`);
  if (!held) return { ok: false, status: 409, error: "lease_lost" };
  const mark = leaseMark(inp.leaseToken);
  const [was] = await rows<{ seq: number }>(sql`select seq from generation_runs where pipeline_id = ${TRY_PIPELINE}
    and meta->>'trial_job_id' = ${inp.id} and meta->>'lease' = ${mark} limit 1`);
  if (was) return { ok: true, seq: was.seq, repeated: true };
  const store = traceStore();
  const seq = await store.allocSeq();
  const runId = randomUUID();
  const starts = inp.steps.map((s) => Date.parse(s.startedAt)).filter(Number.isFinite);
  const latency = inp.steps.reduce((a, s) => a + (s.latencyMs ?? 0), 0);
  const cost = inp.steps.reduce((a, s) => a + (s.costUsd ?? 0), 0);
  const p = getPipeline(TRY_PIPELINE);
  await store.insertRun({
    id: runId, seq, projectId: null, sessionId: null, pipelineId: TRY_PIPELINE, pipelineVersion: p.id === TRY_PIPELINE ? p.version : "s1",
    status: "running", error: null, totalLatencyMs: null, totalCostUsd: null,
    meta: { ...inp.meta, trial_job_id: inp.id, attempt: inp.attempt, lease: mark, steps: inp.steps.length },
    startedAt: starts.length ? new Date(Math.min(...starts)) : new Date(), finishedAt: null,
  });
  let idx = 0;
  for (const s of inp.steps) {
    await store.insertStep({
      id: randomUUID(), runId, idx: idx++, stepName: s.stepName, kind: s.kind, provider: s.provider, model: s.model,
      promptId: s.promptId ?? null, promptVersion: s.promptVersion ?? null, promptText: scrubText(s.promptText),
      params: scrubParams(s.params ?? null), inputText: scrubText(s.inputText), outputText: scrubText(s.outputText),
      status: s.status, errorKind: s.errorKind ?? null, errorMessage: scrubText(s.errorMessage),
      latencyMs: s.latencyMs ?? null, costUsd: s.costUsd ?? null,
      startedAt: new Date(s.startedAt), finishedAt: s.finishedAt ? new Date(s.finishedAt) : null,
    });
  }
  await store.finishRun(runId, { status: inp.status, error: scrubText(inp.error ?? null), totalLatencyMs: latency, totalCostUsd: Math.round(cost * 1e6) / 1e6 });
  await rows(sql`update trial_jobs set trace_run_id = ${runId}, trace_seq = ${seq} where id = ${inp.id}`);
  return { ok: true, seq, repeated: false };
}
