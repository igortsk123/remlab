// Команда владельца конвейеру каталога (план Астры №1008, T-20261228-z177/astra-konveyer-0101 § 2): ТОЛЬКО владелец отправляет, повтор не запускает вторую работу.
// Что такое команда и какие переходы допустимы — `contracts/pipeline-command.ts` (№1007); здесь — кто вправе, откуда текущее состояние и как команда хранится.
// Кабинет только показывает и отправляет разрешённые команды; размеры, стиль и приём моделей решают другие направления (№2, №5, №7), не кабинет.
//
// Допуск — тот же, что у отметки владельца (`otmetkaDopusk`): вход «Админ» живой + роль владельца (`ADMIN_OWNER_PHONES`) + частота. Не владелец — 404 (ручку не нащупать).
// Хранение — журнал «Админ» `admin_audit_log` (только дописывается, «кто» — маска телефона входа); своей таблицы нет, миграции нет:
//   `pipeline.command` — команда (ключ повтора, что видел владелец, что было и что стало; отказ тоже, с `ok = false`);
//   `pipeline.command.closed` — исполнитель конвейера закрыл работу (`closePipelineCommand`) и сказал, чем кончилось (прошёл / не прошёл / снята).
// РАБОТА ЭТАПА — последняя принятая команда с этим этапом (`toStage`); новая принятая команда этапа заменяет прежнюю (исполнитель берёт только последнюю,
// закрыть можно только её). Состояние этапа:
//   работа не закрыта — состояние, в которое её привела команда (в очереди, остановлен, на разборе), вторая такая же работа не принимается;
//   закрыта, а снимок каталога сделан не позже закрытия — исход закрытия (снимок пишется раз в сутки и ещё не знает, чем кончилось);
//   закрыта раньше снимка или команд не было — знак стадии в снимке (c3, `tovary-<mid>.json`).
// Время стадий в снимке (`stadii.<k>.s`) не используется: это метка исходных данных, не время смены знака, и у части стадий её нет (разбор Z4163).
// Повтор: команды по одному объекту идут по очереди (`pg_advisory_xact_lock` на объект, read committed); та же команда (тот же номер у того же объекта) второй раз —
// прежний ответ с `replayed: true`, новой строки нет; тот же номер с другим содержимым — 409 `key_reused`.
// «Продолжить» пройденного этапа ставит в очередь следующий — только если он «не дошёл» и нужен товару (не «не нужна»).

import { sql, type SQL } from "drizzle-orm";
import { db } from "@/lib/db";
import { auditInsert } from "@/lib/admin/audit";
import { NO_STORE, serverError } from "@/lib/admin/http";
import { otmetkaDopusk, type OtmetkaDopuskDeps } from "@/lib/admin/magaziny/otmetka";
import { readTovary, snapshotDir } from "@/lib/admin/magaziny/snimok";
import { adminActorOfRequest } from "@/lib/admin/session";
import { foreignOrigin } from "@/lib/http/origin";
import { PIPELINE_STAGES, nextStage, parseProductId, previousStage, type PipelineStage } from "@/contracts/catalog-pipeline";
import {
  REFUSAL_TEXTS,
  decideCommand,
  pipelineCommand,
  pipelineCommandKey,
  type CommandContext,
  type ControlState,
  type PipelineCommandInput,
  type RefusalCode,
} from "@/contracts/pipeline-command";
import type { SnimokTovar } from "@/contracts/magaziny";

/** Действия в `admin_audit_log`: команда и её закрытие исполнителем. */
export const PIPELINE_COMMAND_ACTION = "pipeline.command";
export const PIPELINE_COMMAND_CLOSED_ACTION = "pipeline.command.closed";
/** Первый ключ замка по объекту (второй — `hashtext(objectId)`), как у входа «Админ» (`lib/admin/login.ts`). */
export const PIPELINE_COMMAND_LOCK = 2027010101;

// ── Текущее состояние ────────────────────────────────────────────────────────

type Znak = SnimokTovar["stadii"]["vybor"]["znak"];

/** Знак стадии в снимке → состояние для команд: ✅ прошёл · ❌ не прошёл · ⏳ в работе · ○ не дошёл · «не нужна» — команд нет (как «не дошёл»). */
export const ZNAK_STATE: Readonly<Record<Znak, ControlState>> = { ok: "done", fail: "failed", wip: "running", wait: "not_reached", na: "not_reached" };

/** Что снимок знает об объекте: знак каждой стадии и когда снимок сделан (ISO). */
export type ObjectReading = { znak: Record<PipelineStage, Znak>; sdelano: string };

/** Чем исполнитель закрыл работу: этап прошёл, не прошёл, работа снята. */
export const CLOSE_OUTCOMES = ["done", "failed", "stopped"] as const;
export type CloseOutcome = (typeof CLOSE_OUTCOMES)[number];

/** Работа этапа — последняя принятая команда с этим этапом: куда она привела этап и закрыта ли (исход и время закрытия, ISO). */
export type StageWork = { to: ControlState; closed: { outcome: CloseOutcome; at: string } | null };
export type Works = Partial<Record<PipelineStage, StageWork>>;

/** Состояние этапа сейчас: открытая работа → её состояние; закрыта, а снимок не новее закрытия → исход закрытия; иначе — снимок. */
export function stateOf(reading: ObjectReading, stage: PipelineStage, works: Works): ControlState {
  const w = works[stage];
  if (w && !w.closed) return w.to;
  if (w?.closed && !(Date.parse(reading.sdelano) > Date.parse(w.closed.at))) return w.closed.outcome;
  return ZNAK_STATE[reading.znak[stage]];
}

/** Все стадии до `stage` (не включая) пройдены в снимке — исходники для неё есть. */
function sourcesFor(reading: ObjectReading, stage: PipelineStage): boolean {
  for (let s = previousStage(stage); s !== null; s = previousStage(s)) if (reading.znak[s] !== "ok") return false;
  return true;
}

/**
 * Контекст для `decideCommand`: состояние этапа сейчас; исходники — для «Продолжить» у пройденного этапа это следующий этап (всё до него пройдено),
 * для остальных — сам этап; качество — проверка этапа пройдена в снимке (✅).
 */
export function contextOf(reading: ObjectReading, stage: PipelineStage, works: Works, command: PipelineCommandInput["command"]): CommandContext {
  const currentState = stateOf(reading, stage, works);
  const target = command === "continue" && currentState === "done" ? (nextStage(stage) ?? stage) : stage;
  return { currentState, sourcesPresent: sourcesFor(reading, target), qualityPassed: reading.znak[stage] === "ok" };
}

/** Решение по команде: контракт №1007 + «Продолжить» ставит следующий этап в очередь, только если тот «не дошёл» и нужен товару. */
export function decide(c: Pick<PipelineCommandInput, "command" | "stage" | "seenState">, reading: ObjectReading, works: Works) {
  const ctx = contextOf(reading, c.stage, works, c.command);
  const d = decideCommand(c, ctx);
  if (d.ok && d.stage !== c.stage && (stateOf(reading, d.stage, works) !== "not_reached" || reading.znak[d.stage] === "na")) {
    return { ctx, d: { ok: false as const, code: "not_allowed_from_state" as const, text: REFUSAL_TEXTS.not_allowed_from_state } };
  }
  return { ctx, d };
}

/** Объект из снимка каталога: номер товара `<mid>_<внешний>` → знаки его стадий и время снимка; нет снимка, магазина или товара — null. */
export async function readFromSnapshot(objectId: string, dir: string = snapshotDir()): Promise<ObjectReading | null> {
  const p = parseProductId(objectId);
  if (!p) return null;
  const snimok = await readTovary(p.mid, dir);
  const t = snimok?.poId.get(objectId);
  if (!snimok || !t || t.mid !== p.mid) return null;
  return { znak: Object.fromEntries(PIPELINE_STAGES.map((s) => [s, t.stadii[s].znak])) as ObjectReading["znak"], sdelano: snimok.sdelano };
}

// ── Отправка ─────────────────────────────────────────────────────────────────

export type CommandAccepted = {
  ok: true;
  replayed: boolean;
  commandId: string;
  objectId: string;
  stage: PipelineStage;
  command: PipelineCommandInput["command"];
  from: ControlState;
  to: ControlState;
  toStage: PipelineStage;
};
export type CommandRefused = { ok: false; replayed: boolean; code: RefusalCode | "key_reused"; text: string };
export type CommandResult = CommandAccepted | CommandRefused;

/** Что лежит в `detail` строки журнала `pipeline.command`. */
type Stored = {
  key: string;
  commandId: string;
  objectId: string;
  stage: PipelineStage;
  command: PipelineCommandInput["command"];
  seenState: ControlState;
  reason: string | null;
  ok: boolean;
  from: ControlState;
  to: ControlState | null;
  toStage: PipelineStage | null;
  code: RefusalCode | null;
};

const KEY_REUSED_TEXT = "Этот номер команды уже использован для другой команды. Обновите экран и отправьте команду снова.";

type Tx = Parameters<Parameters<ReturnType<typeof db>["transaction"]>[0]>[0];
const q = async <T>(ex: Pick<Tx, "execute">, s: SQL): Promise<T[]> => (await ex.execute(s)) as unknown as T[];
const jsonOf = <T>(v: unknown): T => (typeof v === "string" ? (JSON.parse(v) as T) : (v as T));
const lockObject = (tx: Tx, objectId: string) => tx.execute(sql`select pg_advisory_xact_lock(${PIPELINE_COMMAND_LOCK}, hashtext(${objectId}))`);

const samePayload = (a: Stored, c: PipelineCommandInput): boolean =>
  a.objectId === c.objectId && a.stage === c.stage && a.command === c.command && a.seenState === c.seenState && (a.reason ?? null) === (c.reason ?? null);

function resultOf(s: Stored, replayed: boolean): CommandResult {
  if (s.ok && s.to && s.toStage) return { ok: true, replayed, commandId: s.commandId, objectId: s.objectId, stage: s.stage, command: s.command, from: s.from, to: s.to, toStage: s.toStage };
  const code = s.code ?? "not_allowed_from_state";
  return { ok: false, replayed, code, text: REFUSAL_TEXTS[code] };
}

/** Работы объекта: по каждому этапу — последняя принятая команда с этим этапом и её закрытие (если есть). */
async function worksOf(tx: Tx, objectId: string): Promise<Works> {
  const r = await q<{ stage: PipelineStage; to: ControlState; outcome: CloseOutcome | null; closed_at: string | null }>(tx, sql`
    select w.stage, w."to", z.detail->>'outcome' as outcome, to_char(z.at at time zone 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"') as closed_at
    from (select distinct on (c.detail->>'toStage') c.detail->>'toStage' as stage, c.detail->>'to' as "to", c.detail->>'key' as key
          from admin_audit_log c where c.action = ${PIPELINE_COMMAND_ACTION} and c.detail->>'objectId' = ${objectId} and c.detail->>'ok' = 'true'
          order by c.detail->>'toStage', c.id desc) w
    left join lateral (select detail, at from admin_audit_log x where x.action = ${PIPELINE_COMMAND_CLOSED_ACTION} and x.detail->>'objectId' = ${objectId}
          and x.detail->>'key' = w.key order by x.id limit 1) z on true`);
  const out: Works = {};
  for (const x of r) out[x.stage] = { to: x.to, closed: x.outcome && x.closed_at ? { outcome: x.outcome, at: x.closed_at } : null };
  return out;
}

/**
 * Исполнить команду (вызывающий уже проверил, что это владелец). Одна транзакция: очередь по объекту → повтор по ключу → работы этапов → решение → строка журнала.
 * Отказ тоже пишется в журнал (с `ok = false`): повтор того же номера даёт тот же ответ, а владелец видит в журнале, что команду не приняли и почему.
 */
export async function submitPipelineCommand(c: PipelineCommandInput, reading: ObjectReading, actor: string): Promise<CommandResult> {
  const key = pipelineCommandKey(c);
  return db().transaction(
    async (tx): Promise<CommandResult> => {
      await lockObject(tx, c.objectId);
      const [prev] = await q<{ detail: unknown }>(tx, sql`select detail from admin_audit_log
        where action = ${PIPELINE_COMMAND_ACTION} and detail->>'objectId' = ${c.objectId} and detail->>'key' = ${key} order by id limit 1`);
      if (prev) {
        const s = jsonOf<Stored>(prev.detail);
        return samePayload(s, c) ? resultOf(s, true) : { ok: false, replayed: true, code: "key_reused", text: KEY_REUSED_TEXT };
      }
      const { ctx, d } = decide(c, reading, await worksOf(tx, c.objectId));
      const stored: Stored = {
        key,
        commandId: c.commandId,
        objectId: c.objectId,
        stage: c.stage,
        command: c.command,
        seenState: c.seenState,
        reason: c.reason,
        ok: d.ok,
        from: ctx.currentState,
        to: d.ok ? d.to : null,
        toStage: d.ok ? d.stage : null,
        code: d.ok ? null : d.code,
      };
      await tx.execute(auditInsert(PIPELINE_COMMAND_ACTION, null, stored, actor));
      return resultOf(stored, false);
    },
    { isolationLevel: "read committed" },
  );
}

/**
 * Исполнитель конвейера закрыл работу этапа: `outcome` — чем кончилось (прошёл / не прошёл / снята). До следующего снимка этап считается по этому исходу.
 * `key` — `pipelineCommandKey` принятой команды. → true — закрыта сейчас; false — такой принятой команды нет, она уже заменена более новой командой этапа
 * или уже закрыта (повтор закрытия ничего не пишет).
 */
export async function closePipelineCommand(objectId: string, key: string, outcome: CloseOutcome, actor: string, note = ""): Promise<boolean> {
  if (!(CLOSE_OUTCOMES as readonly string[]).includes(outcome)) return false;
  return db().transaction(
    async (tx) => {
      await lockObject(tx, objectId);
      const [cur] = await q<{ key: string }>(tx, sql`select l.detail->>'key' as key from admin_audit_log c
        join admin_audit_log l on l.action = c.action and l.detail->>'objectId' = c.detail->>'objectId' and l.detail->>'toStage' = c.detail->>'toStage' and l.detail->>'ok' = 'true'
        where c.action = ${PIPELINE_COMMAND_ACTION} and c.detail->>'objectId' = ${objectId} and c.detail->>'key' = ${key} and c.detail->>'ok' = 'true'
        order by l.id desc limit 1`);
      if (!cur || cur.key !== key) return false;
      const [z] = await q<{ n: number }>(tx, sql`select count(*)::int as n from admin_audit_log
        where action = ${PIPELINE_COMMAND_CLOSED_ACTION} and detail->>'objectId' = ${objectId} and detail->>'key' = ${key}`);
      if (z!.n) return false;
      await tx.execute(auditInsert(PIPELINE_COMMAND_CLOSED_ACTION, null, { objectId, key, outcome, note: note.slice(0, 300) }, actor));
      return true;
    },
    { isolationLevel: "read committed" },
  );
}

// ── Ручка ────────────────────────────────────────────────────────────────────

export type PipelineCommandDeps = {
  /** Допуск (вход, владелец, частота); по умолчанию настоящий — как у отметки владельца. */
  dopusk?: OtmetkaDopuskDeps;
  /** «Кто» для журнала; по умолчанию маска телефона из cookie входа. */
  actor?: (req: Request) => string;
  /** Знаки стадий объекта и время снимка; по умолчанию снимок каталога. */
  read?: (objectId: string) => Promise<ObjectReading | null>;
};

const json = (body: unknown, status = 200): Response => Response.json(body, { status, headers: NO_STORE });

/**
 * POST /api/admin/pipeline/commands {commandId, objectId, stage, command, seenState, reason} → 200 принято (в т. ч. повтор: `replayed: true`) ·
 * 409 отказ `{error: код, text}` · 400 `bad_body` · 404 не владелец или нет объекта · 403 чужой сайт · 429 частота · 500.
 */
export async function handlePipelineCommand(req: Request, d: PipelineCommandDeps = {}): Promise<Response> {
  const denied = await otmetkaDopusk(req, d.dopusk ?? {});
  if (denied) return denied;
  if (foreignOrigin(req)) return json({ error: "forbidden" }, 403);
  try {
    let raw: unknown = null;
    try {
      raw = await req.json();
    } catch {
      raw = null;
    }
    const z = pipelineCommand.safeParse(raw);
    if (!z.success) return json({ error: "bad_body", issues: z.error.issues.map((i) => ({ path: i.path.join("."), message: i.message })) }, 400);
    const reading = await (d.read ?? ((id: string) => readFromSnapshot(id)))(z.data.objectId);
    if (!reading) return json({ error: "not_found" }, 404);
    const actor = (d.actor ?? ((r: Request) => adminActorOfRequest(r)))(req);
    const r = await submitPipelineCommand(z.data, reading, actor);
    return r.ok ? json(r) : json({ error: r.code, text: r.text, replayed: r.replayed }, 409);
  } catch {
    return serverError();
  }
}
