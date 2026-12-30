// Z195-Э2 (план vyzyvalshchik-01, Астра § 4 п. 4–7): общий учёт вызовов чтения. Решает СЕРВЕР: сколько переходов на API уже было у задания и можно ли открыть ещё один,
// считается здесь, под замком задания, а не по локальному журналу воркера (параллельные чтения комнат и два воркера счёт не обходят).
//   openCall   — воркер спрашивает «можно ли звать API» (до запроса к шлюзу): аренда своя, потолок, один открытый вызов на запрос;
//   callEvent  — «запрос ушёл» / «ответ пришёл»;
//   closeCall  — итог: расход подтверждён / ошибка с кодом (`read-errors.ts`) / запроса не было (`void`).
// Закрытие не требует живой аренды: деньги потрачены — итог записываем всегда, но помечаем `lease_lost`. Платных вызовов тут нет, сети тоже: только база.
import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import apiRules from "@/tools/floorplan/rules/api-opus.json";
import { getPaidRead } from "@/lib/trial/read-switch";

export type CallPath = "api" | "subscription";
export type OpenIn = {
  id: string; jobId: string; workerId: string; key: string; phase: string; path: CallPath; reason: string; transition: boolean; attempt: number; leaseToken: string;
};
export type OpenOut = { ok: true; again: boolean } | { ok: false; code: "api_cap" | "api_open" | "api_off" | "lease_lost" };
export type CloseIn = { ok: boolean; errorCode?: string; usd?: number; tokensIn?: number; tokensOut?: number; requestSent?: boolean; account?: string };
export type CallState = "chosen" | "sent" | "answered" | "settled" | "failed" | "void" | "lost";

/** Не закрытый за столько вызов — «потерян»: воркер пропал. Срок одного вызова 570 с (`api-opus.json: srok_s`) + запас на закрытие. */
export const CALL_LOST_AFTER_MS = 15 * 60_000;
const OPEN = sql`('chosen', 'sent', 'answered')`;
type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(tx: Tx, s: SQL) => (await tx.execute(s)) as unknown as T[];
const at = (d: Date) => d.toISOString();

const capOf = (speed: string | null): number => {
  const cap = Number((apiRules as { perehodov_na_zadanie?: number }).perehodov_na_zadanie ?? 2);
  return speed === "queue" ? 1 : cap;                              // «за сутки» (queue): одна принудительная попытка на 23-м часу, не две
};

/** Сколько раз задание уходило на API из-за нехватки учётки: вызовы-переходы, в которых запрос уходил (или мог уйти: открытые и потерянные). `void` не в счёте. */
export async function transitionsOf(jobId: string): Promise<number> {
  const [r] = (await db().execute(sql`select count(*)::int as n from read_calls where job_id = ${jobId} and transition and path = 'api' and state <> 'void'`)) as unknown as { n: number }[];
  return r?.n ?? 0;
}

export async function openCall(c: OpenIn, now: Date = new Date()): Promise<OpenOut> {
  const off = c.path === "api" ? (await getPaidRead()).off : false;   // рубильник читаем ДО транзакции: getPaidRead берёт своё соединение из пула (max 5) — внутри транзакции 5 параллельных открытий вставали намертво (cpu1, 29.12)
  return db().transaction(async (tx) => {
    await tx.execute(sql`select pg_advisory_xact_lock(hashtext(${"read_calls:" + c.jobId}))`);    // один счёт на задание: параллельные открытия идут по очереди
    const [same] = await q<{ job_id: string }>(tx, sql`select job_id from read_calls where id = ${c.id}`);
    if (same) return same.job_id === c.jobId ? { ok: true, again: true } : { ok: false, code: "lease_lost" };   // ответ на прошлый open потерялся — тот же вызов, счёт не растёт
    const [job] = await q<{ partner_speed: string | null }>(tx, sql`select partner_speed from trial_jobs where id = ${c.jobId} and status = 'running'
      and attempt = ${c.attempt} and lease_token = ${c.leaseToken} and lease_until > now()`);
    if (!job) return { ok: false, code: "lease_lost" };               // платить за задание, которое ведёт другой воркер, нельзя
    if (c.path === "api" && off) return { ok: false, code: "api_off" };   // Z195-Э4: рубильник на сервере — платного вызова нет, запись не создаём (ни денег, ни счёта переходов)
    await tx.execute(sql`update read_calls set state = 'lost', closed_at = coalesce(closed_at, ${at(now)})
      where job_id = ${c.jobId} and state in ${OPEN} and opened_at < ${at(new Date(now.getTime() - CALL_LOST_AFTER_MS))}`);
    if (c.transition && c.path === "api") {
      const [n] = await q<{ n: number }>(tx, sql`select count(*)::int as n from read_calls where job_id = ${c.jobId} and transition and path = 'api' and state <> 'void'`);
      if ((n?.n ?? 0) >= capOf(job.partner_speed)) return { ok: false, code: "api_cap" };
    }
    const [busy] = await q<{ id: string }>(tx, sql`select id from read_calls where job_id = ${c.jobId} and key = ${c.key} and path = 'api' and state in ${OPEN} limit 1`);
    if (c.path === "api" && busy) return { ok: false, code: "api_open" };   // тот же запрос уже идёт: второй платный вызов без ответа на первый не стартует
    await tx.execute(sql`insert into read_calls (id, job_id, worker_id, attempt, lease_token, key, phase, path, reason, transition, opened_at)
      values (${c.id}, ${c.jobId}, ${c.workerId}, ${c.attempt}, ${c.leaseToken}, ${c.key}, ${c.phase}, ${c.path}, ${c.reason.slice(0, 300)}, ${c.transition}, ${at(now)})`);
    await tx.execute(sql`insert into read_call_events (call_id, kind, at, detail) values (${c.id}, 'api_chosen', ${at(now)}, ${JSON.stringify({ reason: c.reason.slice(0, 300), transition: c.transition })}::jsonb)`);
    return { ok: true, again: false };
  });
}

/** `leaseToken` — обращение по токену аренды (агент в очищенном окружении, токена воркера нет): вызов должен быть открыт под этим же токеном, иначе его «нет». */
export async function callEvent(id: string, kind: "request_sent" | "answer_received", detail?: Record<string, unknown>, now: Date = new Date(), leaseToken?: string): Promise<{ ok: boolean }> {
  return db().transaction(async (tx) => {
    const [c] = await q<{ state: CallState }>(tx, sql`select state from read_calls where id = ${id} ${leaseToken ? sql`and lease_token = ${leaseToken}` : sql``} for update`);
    if (!c) return { ok: false };
    const next = kind === "request_sent" ? sql`case when state = 'chosen' then 'sent' else state end` : sql`case when state in ('chosen', 'sent', 'lost') then 'answered' else state end`;
    await tx.execute(sql`update read_calls set state = ${next} where id = ${id} and state in ('chosen', 'sent', 'answered', 'lost')`);
    await tx.execute(sql`insert into read_call_events (call_id, kind, at, detail) values (${id}, ${kind}, ${at(now)}, ${detail ? JSON.stringify(detail) : null}::jsonb)`);
    return { ok: true };
  });
}

/** Итог вызова. Повтор закрытия (ответ потерялся) — тот же итог, расход не удваивается. */
export async function closeCall(id: string, r: CloseIn, now: Date = new Date(), leaseToken?: string): Promise<{ state: CallState | "unknown" }> {
  return db().transaction(async (tx) => {
    const [c] = await q<{ state: CallState; opened_at: string; job_id: string; attempt: number; lease_token: string }>(tx,
      sql`select state, opened_at, job_id, attempt, lease_token from read_calls where id = ${id} ${leaseToken ? sql`and lease_token = ${leaseToken}` : sql``} for update`);
    if (!c) return { state: "unknown" };
    if (c.state === "settled" || c.state === "failed" || c.state === "void") return { state: c.state };   // уже закрыт
    const state: CallState = r.ok ? "settled" : r.requestSent === false ? "void" : "failed";
    const ms = Math.max(0, now.getTime() - new Date(c.opened_at).getTime());
    await tx.execute(sql`update read_calls set state = ${state}, error_code = ${r.ok ? null : (r.errorCode ?? "api_unknown")}, tokens_in = ${r.tokensIn ?? null}, tokens_out = ${r.tokensOut ?? null},
      usd = ${r.usd ?? null}, duration_ms = ${ms}, closed_at = ${at(now)}, acc = ${r.account ?? null} where id = ${id}`);
    const [live] = await q<{ id: string }>(tx, sql`select id from trial_jobs where id = ${c.job_id} and status = 'running' and attempt = ${c.attempt} and lease_token = ${c.lease_token}`);
    if (!live) {
      await tx.execute(sql`update read_calls set lease_lost = true where id = ${id}`);
      await tx.execute(sql`insert into read_call_events (call_id, kind, at) values (${id}, 'lease_lost', ${at(now)})`);
    }
    const kind = state === "settled" ? "spend_confirmed" : state === "void" ? "call_void" : "call_failed";
    await tx.execute(sql`insert into read_call_events (call_id, kind, at, detail) values (${id}, ${kind}, ${at(now)}, ${JSON.stringify({ errorCode: r.errorCode ?? null, usd: r.usd ?? null })}::jsonb)`);
    return { state };
  });
}
