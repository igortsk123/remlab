// Мост прод ↔ воркер DEV (план agent-trial-01, T-A; поправки Codex 09.11). ОГРАЖДЕНИЕ: claim → attempt+1 и новый
// случайный lease_token; heartbeat/result — одним UPDATE с проверкой status/attempt/lease_token/lease_until>now(),
// fail — тем же условием под блокировкой строки. Просроченную аренду result/fail не принимают, а HEARTBEAT её оживляет (Z120, 23.12:
// DNS мигнул на минуту → воркер пережил, а аренда нет): пока задание running и attempt+lease_token свои, удар продлевает аренду и
// после lease_until. Чужому ничего не уходит: claim меняет токен и attempt (reclaim → старый удар отвергнут), исчерпанные —
// отдельным UPDATE в failed/lease_lost (статус уже не running). claim берёт только attempt < max_attempts.

import { sql, type SQL } from "drizzle-orm";
import { type TrialClaimedS1, type TrialFailIn, type TrialHeartbeatIn, type TrialKomnatyPravka } from "@/contracts/trial";
import { db } from "@/lib/db";
import { type Lane, laneFilter, laneOrder, lanePick } from "@/lib/partner-api/lane";
import { NO_FURNITURE, WITH_FURNITURE, settleIfOn, type SettleEx } from "@/lib/partner-api/settle";
import { partnerApiOn } from "@/lib/partner-api/switch";
import { randomToken } from "@/lib/token";
import { TRIAL_LEASE_SEC, TRIAL_QUEUE_FAIL_SEC, TRIAL_WAIT_CAP_QUEUE_MIN, trialWaitCapMin } from "@/lib/trial/config";
import { claimable, iso, jsonOf, notWaiting, rows, terminalSet, workerLeaseHeld } from "@/lib/trial/sql";
import { jobSpeed, retryClamp, vyzovOf } from "@/lib/trial/vyzyvalshchik";

const NOW_ISO = iso(sql`now()`);
export const fence = (f: { id: string; attempt: number; leaseToken: string }) => sql`id = ${f.id} and status = 'running'
  and attempt = ${f.attempt} and lease_token = ${f.leaseToken} and lease_until > now()`;
/** Ограждение УДАРА: то же, но без `lease_until > now()` — удар свой (тот же токен и попытка) оживляет просроченную аренду, пока её никто не забрал. */
export const fenceBeat = (f: { id: string; attempt: number; leaseToken: string }) => sql`id = ${f.id} and status = 'running'
  and attempt = ${f.attempt} and lease_token = ${f.leaseToken}`;
export const spentSet = (v?: number) => sql`spent_usd = greatest(spent_usd, ${v ?? 0}::numeric)`;
const stagePush = (stage: string) => sql`stages || jsonb_build_array(jsonb_build_object('stage', ${stage}::text, 'at', ${NOW_ISO}))`;

/** «Воркер жив» — на каждом опросе, в том числе когда он сам себя притормозил. */
export async function touchWorker(id: string, version?: string, pausedReason?: string): Promise<void> {
  // paused_reason — почему воркер сам себя притормозил (T-try-etazhi-1: «очередь занята»); живой опрос без паузы его снимает
  await db().execute(sql`insert into trial_workers (id, last_seen, version, paused_reason) values (${id}, now(), ${version ?? null}, ${pausedReason ?? null})
    on conflict (id) do update set last_seen = now(), version = excluded.version, paused_reason = excluded.paused_reason`);
}

/** Z101, `TRIAL_WORKER_SINGLE=1`: то же «жив», но строка принадлежит ОДНОМУ запуску (`instance`). Другой запуск того же id принимается, только если
 *  прежний молчит дольше `TRIAL_WORKER_INSTANCE_SEC` (60 с; перезапуск после сбоя) И не держит живую аренду задания/пересборки: при `pool_max = 1`
 *  долгое задание идёт синхронно, опроса нет, но heartbeat продлевает аренду — молчание тогда не «пропал» (Astra v3.6 § 2, `worker.py:640–649`).
 *  Умерший запуск теряет аренду сам (за `TRIAL_LEASE_SEC` без heartbeat) — и id освобождается. Условие — в самом запросе, гонки нет.
 *  `false` — id занят другим живым запуском. Нужна колонка `trial_workers.instance` (`db/init/065-trial-workers-instance.sql`); без флага запрос не выполняется. */
export async function touchWorkerSingle(id: string, instance: string, version?: string, pausedReason?: string, windowSec = 60): Promise<boolean> {
  const r = await rows<{ id: string }>(sql`insert into trial_workers (id, last_seen, version, paused_reason, instance)
    values (${id}, now(), ${version ?? null}, ${pausedReason ?? null}, ${instance})
    on conflict (id) do update set last_seen = now(), version = excluded.version, paused_reason = excluded.paused_reason, instance = excluded.instance
    where trial_workers.instance is null or trial_workers.instance = excluded.instance
       or (trial_workers.last_seen < now() - make_interval(secs => ${windowSec}::int) and not ${workerLeaseHeld(sql.raw("trial_workers"))})
    returning id`);
  return r.length > 0;
}

type Ex = SettleEx;
const exRows = async <T>(ex: Ex, q: SQL): Promise<T[]> => (await ex.execute(q)) as unknown as T[];

/** Смена статуса и расчёт генерации партнёра — ОДНОЙ транзакцией при включённом API (приёмка a1, У1): обрыв между ними не оставит
 *  резерв без возврата и без `plan.ready`. Сбой самого расчёта статус НЕ откатывает (точка сохранения в `settleIfOn`, приёмка a1 К1):
 *  очередь /try идёт дальше, резерв догоняет `settleAll`. Выключено — без транзакции, ровно как на origin/main. */
const settling = <T>(fn: (ex: Ex) => Promise<T>): Promise<T> => (partnerApiOn() ? db().transaction((tx) => fn(tx)) : fn(db()));

/** Серверный срок queue (Z195-Э1): задание партнёра «за сутки» старше 24 ч от приёма, которое ждёт воркера (queued), закрывается честным отказом `stale` с возвратом резерва —
 *  не дожидаясь, пока воркер вернётся с `waiting_capacity` или пройдёт уборка. Идущее сейчас (running, аренда живая) не трогаем. Возврат один: расчёт на задание уникален (`settleSql`). */
export async function failOverdueQueue(): Promise<number> {
  if (!partnerApiOn()) return 0;
  return settling(async (ex) => {
    const r = await exRows<{ id: string }>(ex, sql`update trial_jobs set status = 'failed', error_code = 'stale', ${terminalSet()},
        error_detail = 'ждало подписки дольше 24 ч: сутки на очереди «за сутки» вышли'
      where partner_id is not null and partner_speed = 'queue' and status = 'queued' and ${notWaiting()}
        and created_at <= now() - make_interval(secs => ${TRIAL_QUEUE_FAIL_SEC}::int) returning id`);
    if (r.length) await settleIfOn(ex, sql.join(r.map((x) => sql`${x.id}`), sql`, `));
    return r.length;
  });
}

/** Исчерпанные попытки с истёкшей арендой → failed/lease_lost (иначе висели бы «running» навсегда). */
export async function exhaustExpired(): Promise<number> {
  return settling(async (ex) => {
    const r = await exRows<{ id: string }>(ex, sql`update trial_jobs set status = 'failed', error_code = 'lease_lost', ${terminalSet()}
      where status = 'running' and lease_until < now() and attempt >= max_attempts returning id`);
    if (r.length) await settleIfOn(ex, sql.join(r.map((x) => sql`${x.id}`), sql`, `));   // задание партнёра API — возврат резерва (наш сбой)
    return r.length;
  });
}

type ClaimRow = {
  id: string; kind: string; attempt: number; lease_token: string; lease_until: string; input_mime: string;
  input_bytes: number; input_hash: string | null; listing_text: string | null; budget_usd: string;
  komnaty_state: string | null; komnaty_pravki: unknown; by_machine: boolean; partner: boolean;
  partner_speed: string | null; age_s: number; started_ago_s: number;
};

/** С1 (Э2): после «Далее» — `go` и журнал правок человека; иначе null (задание с `wait` claim не отдаёт — `claimable`). */
const komnatyOf = (r: ClaimRow): TrialClaimedS1["komnaty"] => {
  const go = r.komnaty_state === "go" && r.komnaty_pravki != null
    ? jsonOf<{ pravki?: TrialKomnatyPravka[]; comment?: string; kvartira?: unknown }>(r.komnaty_pravki) : null;
  const comment = go?.comment?.trim();
  const kvartira = Number.isInteger(go?.kvartira) && (go?.kvartira as number) >= 1 ? (go?.kvartira as number) : undefined;   // выбор квартиры на Э2 (§ 3.4)
  return { state: r.komnaty_state === "go" ? "go" : null, pravki: go?.pravki ?? [], ...(comment ? { comment } : {}), ...(kvartira ? { kvartira } : {}) };
};

/** Одно задание под аренду. Выбор — СКАЛЯРНЫМ подзапросом `where id = (select … skip locked limit 1)`: он выполняется один раз
 *  (InitPlan). Вариант `from (select … skip locked limit 1) c where j.id = c.id` при малой статистике идёт Nested Loop с подзапросом
 *  внутри — тот перезапускается на каждую строку, свою же обновлённую пропускает и отдаёт следующую: один claim брал ВСЕ (T-20261109-37). */
export async function claim(workerId: string, lane: Lane = "try"): Promise<TrialClaimedS1 | null> {
  if (lane === "partner" && !partnerApiOn()) return null;       // API выключен — воркеру партнёров заданий нет (`lib/partner-api/lane.ts`)
  await exhaustExpired();
  await failOverdueQueue();                                    // Z195-Э1: сутки queue вышли — отказ с возвратом, задание воркеру не отдаём
  const token = randomToken(24);
  const [r] = await rows<ClaimRow>(sql`update trial_jobs j set status = 'running', attempt = j.attempt + 1,
      lease_token = ${token}, lease_until = now() + make_interval(secs => ${TRIAL_LEASE_SEC}::int), worker_id = ${workerId},
      heartbeat_at = now(), started_at = coalesce(j.started_at, now())
    where j.id = (select id from trial_jobs t where ${claimable(sql.raw("t"))}${laneFilter(sql.raw("t"), lane)}${lanePick(sql.raw("t"), lane)}
      order by ${laneOrder(sql.raw("t"), lane)} for update skip locked limit 1)
    returning j.id, j.kind, j.attempt, j.lease_token, ${iso(sql`j.lease_until`)} as lease_until, j.input_mime, j.input_bytes,
      j.input_hash, j.listing_text, j.budget_usd, j.komnaty_state, j.komnaty_pravki, j.by_machine, j.partner_id is not null as partner,
      j.partner_speed, extract(epoch from now() - j.created_at)::float8 as age_s, extract(epoch from now() - j.started_at)::float8 as started_ago_s`);
  if (!r) return null;
  return {
    id: r.id, kind: r.kind, attempt: r.attempt, leaseToken: r.lease_token, leaseUntil: r.lease_until, inputMime: r.input_mime,
    inputBytes: r.input_bytes, inputHash: r.input_hash, listingText: r.listing_text, budgetUsd: Number(r.budget_usd), byMachine: r.by_machine === true,
    ...(partnerApiOn() ? { partner: r.partner === true, vyzov: vyzovOf(jobSpeed(r.partner === true, r.partner_speed), Number(r.age_s), Number(r.started_ago_s)) } : {}), komnaty: komnatyOf(r),
  };
}

/** Продлить аренду и отметить шаг — и просроченную, если задание ещё running и токен с попыткой свои (`fenceBeat`). null — аренда потеряна
 *  (задание забрал другой воркер — новый токен/attempt, — или оно уже failed/done/отменено). */
export async function heartbeat(h: TrialHeartbeatIn): Promise<{ leaseUntil: string } | null> {
  const [r] = await rows<{ lease_until: string }>(sql`update trial_jobs set
      lease_until = now() + make_interval(secs => ${TRIAL_LEASE_SEC}::int), heartbeat_at = now(),
      stages = case when stage = ${h.stage} then stages else ${stagePush(h.stage)} end, stage = ${h.stage}, ${spentSet(h.spentUsd)}
    where ${fenceBeat(h)} returning ${iso(sql`lease_until`)} as lease_until`);
  return r ? { leaseUntil: r.lease_until } : null;
}

/** Принять результат. "again" — тот же результат той же аренды пришёл повторно (ответ потерялся) — тоже успех. */
export async function acceptResult(
  f: { id: string; attempt: number; leaseToken: string; spentUsd?: number; furniture?: boolean; readSource?: string }, json: string, hash: string,
): Promise<"ok" | "again" | "lease_lost"> {
  const done = await settling(async (ex) => {
    const r = await exRows<{ id: string }>(ex, sql`update trial_jobs set status = 'done', stage = 'done', stages = ${stagePush("done")},
        result = ${json}::jsonb, result_hash = ${hash}, result_version = result_version + 1, error_code = ${f.furniture === false ? NO_FURNITURE : f.furniture === true ? WITH_FURNITURE : null},
        read_source = coalesce(${f.readSource ?? null}::text, read_source),
        ${spentSet(f.spentUsd)}, ${terminalSet()}
      where ${fence(f)} returning id`);
    if (r.length) await settleIfOn(ex, sql`${f.id}`);   // задание партнёра API — списание резерва: планировка получилась (план partner-api-01 § «Как идёт»)
    return r.length > 0;
  });
  if (done) return "ok";
  const same = await rows<{ id: string }>(sql`select id from trial_jobs where id = ${f.id} and status = 'done'
    and attempt = ${f.attempt} and lease_token = ${f.leaseToken} and result_hash = ${hash}`);
  return same.length ? "again" : "lease_lost";
}

/** Сбой у воркера: повторяемый и попытки есть → снова в очередь; иначе failed. `waiting_capacity` попытку не тратит, но не дольше потолка ожидания
 *  (Z120 шаг 4, `trialWaitCapMin`, от первого возврата — `waiting_since`): дальше — честный отказ `stale` («План слишком долго ждал…»), ответ
 *  `{ waitCap: минут }` — ручка отдаёт его воркеру, а тот шлёт тревогу директору. Причина ожидания (лимит подписки / нет денег API / DEV занят) — в `error_detail`.
 *  Потолок у задания партнёра «за сутки» (`partner_speed = 'queue'`) — `TRIAL_WAIT_CAP_QUEUE_MIN` (24 ч), у остальных — `trialWaitCapMin` (директор 24.12, ❓2). */
export async function failJob(f: TrialFailIn, env = process.env): Promise<"queued" | "failed" | { waitCap: number } | "lease_lost"> {
  return db().transaction(async (tx) => {
    const capMin = sql`(case when partner_speed = 'queue' then ${TRIAL_WAIT_CAP_QUEUE_MIN}::int else ${trialWaitCapMin(env)}::int end)`;
    // у queue сутки считаются и от ПРИЁМА (Z195-Э1, «через 24 ч — отказ»), а не только от первого возврата: задание, которое долго не доходило до воркера, закрывается ровно по сроку
    const got = (await tx.execute(sql`select attempt, max_attempts, ${capMin} as cap_min,
        (coalesce(waiting_since, now()) <= now() - make_interval(mins => ${capMin})
          or (partner_speed = 'queue' and partner_id is not null and created_at <= now() - make_interval(secs => ${TRIAL_QUEUE_FAIL_SEC}::int))) as wait_over,
        partner_id is not null as partner, partner_speed, extract(epoch from now() - created_at)::float8 as age_s
      from trial_jobs where ${fence(f)} for update`)) as unknown as { attempt: number; max_attempts: number; cap_min: number; wait_over: boolean; partner: boolean; partner_speed: string | null; age_s: number }[];
    const cur = got[0];
    if (!cur) return "lease_lost";
    const waiting = f.code === "waiting_capacity";
    const capped = waiting && cur.wait_over;
    const refund = waiting && !capped;
    const attempt = refund ? cur.attempt - 1 : cur.attempt;
    const requeue = (refund || f.retryable) && attempt < cur.max_attempts && !capped;
    const code = refund ? null : f.code;
    // серверный таймер (Z195-Э1): повтор ждущего задания — не позже ближайшей границы срока (2 мин у online/человека; 23 ч и 24 ч у queue); API партнёров выключен — как просил воркер
    const retrySec = refund && partnerApiOn() ? retryClamp(jobSpeed(cur.partner, cur.partner_speed), Number(cur.age_s), f.retryAfterSec ?? 30) : (f.retryAfterSec ?? 30);
    const why = f.detail?.slice(0, 2000) ?? null;
    const detail = capped ? `ждало мощности дольше ${cur.cap_min} мин: ${why ?? "без причины"}`.slice(0, 2000) : why;
    await tx.execute(requeue
      ? sql`update trial_jobs set status = 'queued', attempt = ${attempt}, lease_token = null, lease_until = null,
          next_run_at = now() + make_interval(secs => ${retrySec}::int), error_code = ${code},
          waiting_since = ${refund ? sql`coalesce(waiting_since, now())` : sql`waiting_since`},
          error_detail = ${detail}, ${spentSet(f.spentUsd)} where id = ${f.id}`
      : sql`update trial_jobs set status = 'failed', error_code = ${capped ? "stale" : waiting ? "timeout" : f.code},
          error_detail = ${detail}, ${spentSet(f.spentUsd)}, ${terminalSet()} where id = ${f.id}`);
    // задание партнёра API — возврат резерва: «не план» (решает Gemini, TG 4851 ❓306) и наш сбой не списываются
    if (!requeue) await settleIfOn(tx, sql`${f.id}`);
    return requeue ? "queued" : capped ? { waitCap: cur.cap_min } : "failed";
  });
}

/** Имя файла задания для ТЕКУЩЕЙ аренды; undefined — аренды нет, null — файл уже удалён по сроку. */
export async function leasedInput(f: { id: string; attempt: number; leaseToken: string }): Promise<{ name: string | null; mime: string } | undefined> {
  const [r] = await rows<{ input_path: string | null; input_mime: string }>(sql`select input_path, input_mime from trial_jobs where ${fence(f)}`);
  return r ? { name: r.input_path, mime: r.input_mime } : undefined;
}

/** Сколько заданий ждут воркера (и отложенные повторы, и зависшие с истёкшей арендой): каждое съест прогон суточного потолка, а воркер их не видит —
 *  «осталось» для пачки = потолок − занято − это число (Z75). Идущие сейчас (аренда жива) не считаем: воркер знает их сам (`in_flight`). */
export async function queuedCount(): Promise<number> {
  const t = sql.raw("j");
  const [r] = await rows<{ n: number }>(sql`select count(*)::int as n from trial_jobs j where ${claimable(t)}
    or (j.status = 'queued' and j.attempt < j.max_attempts and j.input_path is not null and ${notWaiting(t)})`);
  return r?.n ?? 0;
}
