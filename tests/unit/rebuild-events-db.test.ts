import { promises as fs, readFileSync } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { rebuildDedup, rebuildDetail, rebuildEvent, recordRebuildEvent, type RebuildEventName } from "@/lib/trial/rebuild-events";
import { usageStats } from "@/lib/usage/emit";
import { MemoryUsageStore, type Exec, type JobInfo, type PutOpts, type UsageRow } from "@/lib/usage/store";

// Z4102 · план Астры №1033: начало, завершение и ошибка пересборки попадают в историю задания (`usage_events`, строка с `job_id`). Тест отличает правильное от неправильного:
// что именно записано (имя, задание, поля), что записано РОВНО ОДИН раз, что не записывается (нет задания / нет версии), что ошибка получает слово словаря страницы, что сбой
// записи пересборку не ломает. Первая половина — на памяти процесса (всегда), вторая — на настоящей Postgres (только при TEST_DATABASE_URL, пустая база).
// Файл назван `.test.ts`: vitest здесь берёт только `tests/unit/**/*.test.ts`.

const JOB = "J".repeat(22);
const OTHER = "K".repeat(22);
const src = (p: string): string => readFileSync(new URL(`../../${p}`, import.meta.url), "utf8");
const jobInfo = (): JobInfo => ({ partnerId: "p1", isTest: false, staffId: 7, channel: "lk", status: "done", editKeyHash: null, open: true });
const names = ["rebuild.started", "rebuild.done", "rebuild.failed"] as const satisfies readonly RebuildEventName[];

/** Хранилище на памяти, которое запоминает, в какую транзакцию его просили писать. */
class SpyStore extends MemoryUsageStore {
  txSeen: (Exec | undefined)[] = [];
  fail = false;
  override async put(row: UsageRow, o: PutOpts, tx?: Exec) {
    this.txSeen.push(tx);
    if (this.fail) throw new Error("store_down");
    return super.put(row, o);
  }
}

let store: SpyStore;
const rows = (name?: string) => store.rows.filter((r) => (name ? r.event === name : true));
const flush = () => new Promise<void>((r) => setTimeout(r, 0));

beforeEach(() => {
  store = new SpyStore();
  (globalThis as unknown as { __remlabUsage?: unknown }).__remlabUsage = store;
  store.jobs.set(JOB, jobInfo());
  usageStats.failed = 0; usageStats.written = 0; usageStats.lastError = "";
  vi.spyOn(console, "info").mockImplementation(() => undefined);
});

describe("что попадает в историю задания", () => {
  it("начало: событие, задание в колонке, номер пересборки, вид и попытка; компания и автор берутся из задания", async () => {
    expect(await recordRebuildEvent("rebuild.started", { jobId: JOB, rebuildId: "reb-1", kind: "edit_room", attempt: 1 })).toBe("sent");
    expect(rows()).toHaveLength(1);
    expect(rows()[0]).toMatchObject({ event: "rebuild.started", jobId: JOB, partnerId: "p1", staffId: 7, channel: "lk", meta: { rebuildId: "reb-1", kind: "edit_room", attempt: 1 } });
  });

  it("завершение: версия, причина, длительность и затронутые комнаты", async () => {
    await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1", version: 7, cause: "edit_room", durationMs: 41_500, affectedRooms: ["kitchen-1", "hall-2"] });
    expect(rows("rebuild.done")[0]).toMatchObject({ jobId: JOB, meta: { rebuildId: "reb-1", version: 7, cause: "edit_room", durationMs: 41_500, affectedRooms: ["kitchen-1", "hall-2"] } });
  });

  it("ошибка: слово из словаря страницы — внутренний код воркера переводится, незнакомый становится pipeline_error", async () => {
    const cases: [string, string][] = [["lease_lost", "lost"], ["waiting_capacity", "timeout"], ["edits_conflict", "no_match"], ["stale", "stale"], ["stopped", "stopped"], ["boom", "pipeline_error"]];
    for (const [i, [inner, shown]] of cases.entries()) {
      await recordRebuildEvent("rebuild.failed", { jobId: JOB, rebuildId: `reb-${i}`, code: inner });
      expect(rows("rebuild.failed")[i]!.meta, inner).toEqual({ rebuildId: `reb-${i}`, code: shown });
    }
    await recordRebuildEvent("rebuild.failed", { jobId: JOB, rebuildId: "reb-x" });   // кода нет совсем — тоже слово словаря, а не пустое поле
    expect(rows("rebuild.failed").at(-1)!.meta).toEqual({ rebuildId: "reb-x", code: "pipeline_error" });
  });

  it("история одной пересборки собирается по номеру и заданию: начало → завершение; чужое задание не смешивается", async () => {
    store.jobs.set(OTHER, jobInfo());
    await recordRebuildEvent("rebuild.started", { jobId: JOB, rebuildId: "reb-1", attempt: 1 });
    await recordRebuildEvent("rebuild.started", { jobId: OTHER, rebuildId: "reb-9", attempt: 1 });
    await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1", version: 3 });
    const mine = rows().filter((r) => r.jobId === JOB).map((r) => `${r.event}:${String(r.meta.rebuildId)}`);
    expect(mine).toEqual(["rebuild.started:reb-1", "rebuild.done:reb-1"]);
    expect(rows().filter((r) => r.jobId === OTHER).map((r) => r.event)).toEqual(["rebuild.started"]);
  });
});

describe("ровно один раз", () => {
  it("завершение и ошибка одной пересборки — одна запись, сколько бы раз ни позвали; другая пересборка — своя", async () => {
    for (let i = 0; i < 3; i++) await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1", version: 4 });
    for (let i = 0; i < 3; i++) await recordRebuildEvent("rebuild.failed", { jobId: JOB, rebuildId: "reb-2", code: "stale" });
    await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-3", version: 5 });
    expect(rows("rebuild.done").map((r) => r.meta.rebuildId)).toEqual(["reb-1", "reb-3"]);
    expect(rows("rebuild.failed")).toHaveLength(1);
  });

  it("начало — по попытке: повтор после сбоя (попытка 2) пишется отдельно, тот же вызов дважды — один раз", async () => {
    await recordRebuildEvent("rebuild.started", { jobId: JOB, rebuildId: "reb-1", attempt: 1 });
    await recordRebuildEvent("rebuild.started", { jobId: JOB, rebuildId: "reb-1", attempt: 1 });
    await recordRebuildEvent("rebuild.started", { jobId: JOB, rebuildId: "reb-1", attempt: 2 });
    expect(rows("rebuild.started").map((r) => r.meta.attempt)).toEqual([1, 2]);
    expect(rebuildDedup("rebuild.started", { rebuildId: "reb-1" })).toBe("rebuild.started|reb-1|0");   // попытка не названа — нулевая
    expect(rebuildDedup("rebuild.done", { rebuildId: "reb-1", version: 9 })).toBe("rebuild.done|reb-1");
  });
});

describe("что в историю не попадает и что не ломается", () => {
  it("без задания — ничего не пишем (писать некуда) и не падаем; без версии у завершения — тоже нет", async () => {
    for (const n of names) expect(await recordRebuildEvent(n, { rebuildId: "reb-1", version: 1, code: "stale" }), n).toBe("no_job");
    expect(await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1" })).toBe("bad_fields");
    expect(await recordRebuildEvent("rebuild.started", { jobId: JOB })).toBe("bad_fields");   // номера пересборки нет — собрать историю нечем
    expect(rows()).toHaveLength(0);
  });

  it("поле не по форме (причина с пробелами, длительность NaN, вид с заглавными) отбрасывается, а сам факт остаётся", async () => {
    await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1", version: 2, cause: "Bad Cause!", durationMs: Number.NaN, affectedRooms: ["ok", "плохой ключ"] });
    expect(rows("rebuild.done")[0]!.meta).toEqual({ rebuildId: "reb-1", version: 2 });
    await recordRebuildEvent("rebuild.started", { jobId: JOB, rebuildId: "reb-2", kind: "Edit Room", attempt: 1 });
    expect(rows("rebuild.started")[0]!.meta).toEqual({ rebuildId: "reb-2" });
    expect(rebuildDetail("rebuild.done", { rebuildId: "reb-1" })).toBeNull();
  });

  it("сбой хранилища пересборку не ломает: вызов возвращается без исключения, сбой посчитан", async () => {
    store.fail = true;
    await expect(recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1", version: 2 })).resolves.toBe("sent");
    expect(usageStats.failed).toBe(1);
    expect(rows()).toHaveLength(0);
    store.fail = false;
    await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1", version: 2 });   // потом работает, ключ дублей не «сгорел»
    expect(rows("rebuild.done")).toHaveLength(1);
  });

  it("rebuildEvent — то, что зовёт воркер: ничего не возвращает и не ждёт, но запись доходит", async () => {
    expect(rebuildEvent("rebuild.started", { jobId: JOB, rebuildId: "reb-1", attempt: 1 })).toBeUndefined();
    await flush();
    expect(rows("rebuild.started")).toHaveLength(1);
    store.fail = true;
    expect(() => rebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-2", version: 1 })).not.toThrow();
    await flush();
  });

  it("запись идёт в транзакцию вызывающего, если её передали; без неё — сама по себе", async () => {
    const tx: Exec = { execute: async () => [] };
    await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1", version: 1 }, tx);
    await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-2", version: 1 });
    expect(store.txSeen).toEqual([tx, undefined]);
    rebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-3", version: 1 }, tx);   // и через то, что зовёт воркер
    await flush();
    expect(store.txSeen.at(-1)).toBe(tx);
  });

  it("журнал службы, как и раньше: на каждое событие одна строка JSON с именем (даже когда писать в историю нечего)", async () => {
    const info = vi.mocked(console.info);
    await recordRebuildEvent("rebuild.done", { jobId: JOB, rebuildId: "reb-1", version: 1 });
    await recordRebuildEvent("rebuild.failed", { rebuildId: "reb-2", code: "stale" });   // без задания — в историю нет, в журнале есть
    const lines = info.mock.calls.map((c) => JSON.parse(String(c[0])) as { event: string; rebuildId: string });
    expect(lines.map((l) => `${l.event}:${l.rebuildId}`)).toEqual(["rebuild.done:reb-1", "rebuild.failed:reb-2"]);
  });
});

describe("воркер зовёт именно это", () => {
  it("четыре места воркера: остановлена компания (failed/stopped), взята (started с попыткой), опубликована (done), отказ (failed) — и имена событий есть в закрытом списке", () => {
    const w = src("lib/trial/repo-rebuild-worker.ts");
    for (const n of names) expect(w, n).toContain(`rebuildEvent("${n}"`);
    expect(w).toContain('rebuildEvent("rebuild.started", { jobId: r.job_id, rebuildId: r.id, kind: r.kind, attempt: r.attempt })');
    const ev = src("lib/usage/events.ts");
    for (const n of names) expect(ev, n).toContain(`"${n}"`);
  });
});

// ─────────── настоящая Postgres: строка в usage_events, уникальный ключ дублей ───────────
const DB_URL = process.env.TEST_DATABASE_URL;
const P = "rbev-";
const DBJOB = `${P}job-1`.padEnd(22, "x");

describe.skipIf(!DB_URL)("события пересборки в таблице usage_events (real postgres)", () => {
  let pg: postgresT.Sql;
  let dbLock: TrialDbLock | undefined;
  beforeAll(async () => {
    dbLock = await lockTrialDb(DB_URL!);
    process.env.DATABASE_URL = DB_URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(DB_URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
  }, TRIAL_DB_LOCK_WAIT_MS);
  // и по ключу дублей: строка без задания (`job_id` пуст) от прежнего сбойного прогона держала бы ключ и прятала новую запись
  const clean = async () => { await pg`delete from usage_events where job_id like ${P + "%"} or dedup like ${"rebuild.%|reb-db-%"}`; await pg`delete from usage_daily where event like 'rebuild.%'`; };
  beforeEach(async () => {
    delete (globalThis as { __remlabUsage?: unknown }).__remlabUsage;   // настоящее хранилище вместо памяти
    await clean();
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  it("три события одной пересборки лежат в таблице с заданием в колонке; повтор завершения строк не добавляет", async () => {
    await recordRebuildEvent("rebuild.started", { jobId: DBJOB, rebuildId: "reb-db-1", kind: "edit_room", attempt: 1 });
    await recordRebuildEvent("rebuild.done", { jobId: DBJOB, rebuildId: "reb-db-1", version: 6, cause: "edit_room", affectedRooms: ["kitchen-1"], durationMs: 1200 });
    await recordRebuildEvent("rebuild.done", { jobId: DBJOB, rebuildId: "reb-db-1", version: 6, cause: "edit_room", affectedRooms: ["kitchen-1"], durationMs: 1200 });
    await recordRebuildEvent("rebuild.failed", { jobId: DBJOB, rebuildId: "reb-db-2", code: "lease_lost" });
    const r = await pg<{ event: string; job_id: string; meta: Record<string, unknown>; dedup: string }[]>`select event, job_id, meta, dedup from usage_events where job_id = ${DBJOB} order by id`;
    expect(r.map((x) => x.event)).toEqual(["rebuild.started", "rebuild.done", "rebuild.failed"]);
    expect(r[1]).toMatchObject({ job_id: DBJOB, meta: { rebuildId: "reb-db-1", version: 6, cause: "edit_room", affectedRooms: ["kitchen-1"], durationMs: 1200 }, dedup: "rebuild.done|reb-db-1" });
    expect(r[2]!.meta).toEqual({ rebuildId: "reb-db-2", code: "lost" });
  });
});
