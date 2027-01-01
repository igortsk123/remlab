// Команда владельца конвейеру каталога (план Астры №1008, T-20261228-z177/astra-konveyer-0101 § 2): ТОЛЬКО владелец отправляет, повтор не запускает вторую работу.
// Что такое команда и какие переходы допустимы — `contracts/pipeline-command.ts` (№1007); здесь — кто вправе, откуда текущее состояние и как команда хранится.
// Кабинет только показывает и отправляет разрешённые команды; размеры, стиль и приём моделей решают другие направления (№2, №5, №7), не кабинет.
//
// Допуск — тот же, что у отметки владельца (`otmetkaDopusk`): вход «Админ» живой + роль владельца (`ADMIN_OWNER_PHONES`) + частота. Не владелец — 404 (ручку не нащупать).
// Хранение — журнал «Админ» `admin_audit_log` (только дописывается, «кто» — маска телефона входа); своей таблицы нет, миграции нет:
//   `pipeline.command` — команда (ключ повтора, что видел владелец, что было и что стало; отказ тоже, с `ok = false`);
//   `pipeline.command.closed` — исполнитель конвейера закрыл принятую команду (`closePipelineCommand`): работа сделана или снята.
// Принятая и не закрытая команда — ОТКРЫТАЯ РАБОТА: пока она открыта, этап в её состоянии (повтор в очереди, остановлен, на разборе), и вторая такая же работа
// не принимается. Время в снимке не сравниваем: `stadii.<k>.s` — метка исходных данных стадии, не время смены знака, а у части стадий её нет (разбор Z4163).
// Закрыта (или команд не было) — верен снимок каталога (c3, `tovary-<mid>.json`).
// Повтор: команды по одному объекту идут по очереди (`pg_advisory_xact_lock` на объект, read committed); та же команда (тот же номер у того же объекта) второй раз —
// прежний ответ с `replayed: true`, новой строки нет; тот же номер с другим содержимым — 409 `key_reused`.
// «Продолжить» пройденного этапа ставит в очередь следующий — только если он «не дошёл» (не в работе, не в очереди, не остановлен, не на разборе).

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

/** Что снимок знает об объекте: знак каждой стадии. */
export type ObjectReading = Record<PipelineStage, Znak>;

/** Открытые (принятые и не закрытые) работы объекта: этап → состояние, в которое его привела последняя принятая команда. */
export type OpenWork = Partial<Record<PipelineStage, ControlState>>;

/** Состояние этапа сейчас: есть открытая работа — её состояние; нет — снимок. */
export function stateOf(reading: ObjectReading, stage: PipelineStage, open: OpenWork): ControlState {
  return open[stage] ?? ZNAK_STATE[reading[stage]];
}

/** Все стадии до `stage` (не включая) пройдены в снимке — исходники для неё есть. */
function sourcesFor(reading: ObjectReading, stage: PipelineStage): boolean {
  for (let s = previousStage(stage); s !== null; s = previousStage(s)) if (reading[s] !== "ok") return false;
  return true;
}

/**
 * Контекст для `decideCommand`: состояние этапа сейчас; исходники — для «Продолжить» у пройденного этапа это следующий этап (всё до него пройдено),
 * для остальных — сам этап; качество — проверка этапа пройдена в снимке (✅).
 */
export function contextOf(reading: ObjectReading, stage: PipelineStage, open: OpenWork, command: PipelineCommandInput["command"]): CommandContext {
  const currentState = stateOf(reading, stage, open);
  const target = command === "continue" && currentState === "done" ? (nextStage(stage) ?? stage) : stage;
  return { currentState, sourcesPresent: sourcesFor(reading, target), qualityPassed: reading[stage] === "ok" };
}

/** Решение по команде: контракт №1007 + «Продолжить» ставит следующий этап в очередь, только если тот «не дошёл» (иначе там уже идёт или стоит работа). */
export function decide(c: Pick<PipelineCommandInput, "command" | "stage" | "seenState">, reading: ObjectReading, open: OpenWork) {
  const ctx = contextOf(reading, c.stage, open, c.command);
  const d = decideCommand(c, ctx);
  if (d.ok && d.stage !== c.stage && stateOf(reading, d.stage, open) !== "not_reached") {
    return { ctx, d: { ok: false as const, code: "not_allowed_from_state" as const, text: REFUSAL_TEXTS.not_allowed_from_state } };
  }
  return { ctx, d };
}

/** Объект из снимка каталога: номер товара `<mid>_<внешний>` → знаки его стадий; нет снимка, магазина или товара — null. */
export async function readFromSnapshot(objectId: string, dir: string = snapshotDir()): Promise<ObjectReading | null> {
  const p = parseProductId(objectId);
  if (!p) return null;
  const snimok = await readTovary(p.mid, dir);
  const t = snimok?.poId.get(objectId);
  if (!snimok || !t || t.mid !== p.mid) return null;
  return Object.fromEntries(PIPELINE_STAGES.map((s) => [s, t.stadii[s].znak])) as ObjectReading;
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

/** Открытые работы объекта: по каждому этапу — последняя принятая команда, если её ключ не закрыт исполнителем. */
async function openWork(tx: Tx, objectId: string): Promise<OpenWork> {
  const r = await q<{ stage: PipelineStage; to: ControlState; closed: boolean }>(tx, sql`select distinct on (c.detail->>'toStage') c.detail->>'toStage' as stage, c.detail->>'to' as "to",
      exists (select 1 from admin_audit_log z where z.action = ${PIPELINE_COMMAND_CLOSED_ACTION} and z.detail->>'objectId' = ${objectId} and z.detail->>'key' = c.detail->>'key') as closed
    from admin_audit_log c where c.action = ${PIPELINE_COMMAND_ACTION} and c.detail->>'objectId' = ${objectId} and c.detail->>'ok' = 'true'
    order by c.detail->>'toStage', c.id desc`);
  const out: OpenWork = {};
  for (const x of r) if (!x.closed) out[x.stage] = x.to;
  return out;
}

/**
 * Исполнить команду (вызывающий уже проверил, что это владелец). Одна транзакция: очередь по объекту → повтор по ключу → открытые работы → решение → строка журнала.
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
      const { ctx, d } = decide(c, reading, await openWork(tx, c.objectId));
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
 * Исполнитель конвейера закрыл принятую команду (работа сделана или снята): после этого этап снова считается по снимку. `key` — `pipelineCommandKey`.
 * → true — закрыта сейчас; false — такой принятой команды нет или она уже закрыта (повтор закрытия ничего не пишет).
 */
export async function closePipelineCommand(objectId: string, key: string, outcome: string, actor: string): Promise<boolean> {
  return db().transaction(
    async (tx) => {
      await lockObject(tx, objectId);
      const [c] = await q<{ n: number }>(tx, sql`select count(*)::int as n from admin_audit_log
        where action = ${PIPELINE_COMMAND_ACTION} and detail->>'objectId' = ${objectId} and detail->>'key' = ${key} and detail->>'ok' = 'true'`);
      const [z] = await q<{ n: number }>(tx, sql`select count(*)::int as n from admin_audit_log
        where action = ${PIPELINE_COMMAND_CLOSED_ACTION} and detail->>'objectId' = ${objectId} and detail->>'key' = ${key}`);
      if (!c!.n || z!.n) return false;
      await tx.execute(auditInsert(PIPELINE_COMMAND_CLOSED_ACTION, null, { objectId, key, outcome: outcome.slice(0, 300) }, actor));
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
  /** Знаки стадий объекта; по умолчанию снимок каталога. */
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
