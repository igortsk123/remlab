import { readFileSync } from "node:fs";
import { beforeEach, describe, expect, it } from "vitest";
import { usageEvent, usageStats } from "@/lib/usage/emit";
import { EVENTS, ROOM_FOTO_STATES, isEventName, type UsageEventName } from "@/lib/usage/events";
import { REBUILD_ERR } from "@/lib/trial/rebuild-kody";
import { MemoryUsageStore, type JobInfo } from "@/lib/usage/store";

// Z4173 · план Астры №1032: разрешённые события пересборки (`rebuild.started|done|failed`) и фотографии (`render.*`) имеют проверяемые поля — обязательные, допустимые значения, пределы.
// Тест отличает правильное от неправильного: на каждое событие — верная запись, запись без обязательного поля, с недопустимым значением, и проверка через `usageEvent` на памяти процесса.
// Файл назван `.test.ts`, а не `.test.tsx`, как в брифе: vitest здесь берёт только `tests/unit/**/*.test.ts`.

const JOB = "J".repeat(22);
const T0 = new Date("2027-01-01T12:00:00Z");
const jobInfo = (): JobInfo => ({ partnerId: "p1", isTest: false, staffId: 7, channel: "lk", status: "done", editKeyHash: null, open: true });
const src = (p: string): string => readFileSync(new URL(`../../${p}`, import.meta.url), "utf8");

const ok = (name: UsageEventName, detail: unknown): boolean => EVENTS[name].safeParse(detail).success;
const out = (name: UsageEventName, detail: unknown): Record<string, unknown> => EVENTS[name].parse(detail) as Record<string, unknown>;
/** Запись без одного поля. */
const omit = (o: Record<string, unknown>, key: string): Record<string, unknown> => Object.fromEntries(Object.entries(o).filter(([k]) => k !== key));

const REBUILD = ["rebuild.started", "rebuild.done", "rebuild.failed"] as const;
const RENDER = ["render.queued", "render.started", "render.ready", "render.invalidated", "render.failed"] as const;

// Поля в том виде, в каком их шлёт код (после переименования `emitRender`: room_id → колонка room_key, bundle_version → version, code → reason).
const REBUILD_STARTED = { rebuildId: "reb-1", kind: "edit_room", attempt: 1 };
const REBUILD_DONE = { rebuildId: "reb-1", version: 7, cause: "edit_room", affectedRooms: ["kitchen-1", "hall-2"], durationMs: 41_500 };
const REBUILD_FAILED = { rebuildId: "reb-1", code: "pipeline_error" };
const RENDER_OK = { version: 7, cause: "edit_room", scene_sig: "bundle:0123456789abcdef", frame_key: "frames/J/kitchen-1/a.jpg", executor: "salad", cost_rub: 0 };
const RENDER_INVALIDATED = { version: 7, cause: "edit_room", prev_state: "ready", scene_sig: "a1b2c3" };
const RENDER_FAILED = { version: 7, reason: "render_failed", refusal: false, executor: "salad" };

let store: MemoryUsageStore;
beforeEach(() => {
  store = new MemoryUsageStore();
  (globalThis as unknown as { __remlabUsage?: unknown }).__remlabUsage = store;
  store.jobs.set(JOB, jobInfo());
  usageStats.failed = 0; usageStats.written = 0; usageStats.lastError = "";
});

describe("список событий: имена, которые шлёт код, разрешены", () => {
  it("все восемь событий есть в закрытом списке", () => {
    for (const n of [...REBUILD, ...RENDER]) expect(isEventName(n), n).toBe(true);
  });

  it("каждое имя, которое код пересборки и фото подставляет в вызов, есть в списке (опечатка в имени не пройдёт молча)", () => {
    const used = new Set<string>();
    for (const file of ["lib/trial/repo-rebuild-worker.ts", "lib/trial/rebuild-events.ts"]) for (const m of src(file).matchAll(/"(rebuild\.(?:started|done|failed))"/g)) used.add(m[1]!);
    for (const m of src("lib/trial/foto-actual.ts").matchAll(/emitRender\("(render\.[a-z]+)"/g)) used.add(m[1]!);
    expect(used.size, "код шлёт все три события пересборки и все пять событий фото").toBe(8);
    for (const n of used) expect(isEventName(n), `«${n}» есть в коде, но нет в lib/usage/events.ts`).toBe(true);
  });

  it("неизвестное имя рядом не разрешено", () => {
    expect(isEventName("rebuild.started2")).toBe(false);
    expect(isEventName("rebuild.finished")).toBe(false);
    expect(isEventName("render.done")).toBe(false);
  });
});

describe("пересборка: поля событий", () => {
  it("верные записи проходят и возвращаются без изменений", () => {
    expect(out("rebuild.started", REBUILD_STARTED)).toEqual(REBUILD_STARTED);
    expect(out("rebuild.done", REBUILD_DONE)).toEqual(REBUILD_DONE);
    expect(out("rebuild.failed", REBUILD_FAILED)).toEqual(REBUILD_FAILED);
  });

  it("номер пересборки обязателен у всех трёх и должен быть похож на номер", () => {
    for (const [n, d] of [["rebuild.started", REBUILD_STARTED], ["rebuild.done", REBUILD_DONE], ["rebuild.failed", REBUILD_FAILED]] as const) {
      expect(ok(n, omit(d, "rebuildId")), `${n}: без rebuildId`).toBe(false);
      expect(ok(n, { ...d, rebuildId: "" }), `${n}: пустой rebuildId`).toBe(false);
      expect(ok(n, { ...d, rebuildId: "a b" }), `${n}: пробел в rebuildId`).toBe(false);
      expect(ok(n, { ...d, rebuildId: "x".repeat(65) }), `${n}: rebuildId длиннее 64`).toBe(false);
    }
  });

  it("начало: вид и попытка необязательны, но если есть — в пределах", () => {
    expect(ok("rebuild.started", { rebuildId: "reb-1" })).toBe(true);
    expect(ok("rebuild.started", { ...REBUILD_STARTED, attempt: -1 })).toBe(false);
    expect(ok("rebuild.started", { ...REBUILD_STARTED, attempt: 101 })).toBe(false);
    expect(ok("rebuild.started", { ...REBUILD_STARTED, attempt: 1.5 })).toBe(false);
    expect(ok("rebuild.started", { ...REBUILD_STARTED, kind: "Edit Room" })).toBe(false);
  });

  it("завершение: версия обязательна — по ней история знает, какая версия вышла", () => {
    expect(ok("rebuild.done", omit(REBUILD_DONE, "version"))).toBe(false);
    expect(ok("rebuild.done", { ...REBUILD_DONE, version: -1 })).toBe(false);
    expect(ok("rebuild.done", { ...REBUILD_DONE, version: "7" })).toBe(false);
    expect(ok("rebuild.done", { rebuildId: "reb-1", version: 0 })).toBe(true);
  });

  it("завершение: затронутые комнаты — список номеров не длиннее 200; время — неотрицательное, не больше суток", () => {
    expect(ok("rebuild.done", { ...REBUILD_DONE, affectedRooms: [] })).toBe(true);
    expect(ok("rebuild.done", { ...REBUILD_DONE, affectedRooms: Array.from({ length: 201 }, (_, i) => `r${i}`) })).toBe(false);
    expect(ok("rebuild.done", { ...REBUILD_DONE, affectedRooms: ["kitchen 1"] })).toBe(false);
    expect(ok("rebuild.done", { ...REBUILD_DONE, affectedRooms: "kitchen-1" })).toBe(false);
    expect(ok("rebuild.done", { ...REBUILD_DONE, durationMs: -1 })).toBe(false);
    expect(ok("rebuild.done", { ...REBUILD_DONE, durationMs: 86_400_001 })).toBe(false);
    expect(ok("rebuild.done", { ...REBUILD_DONE, cause: "Edit Room" })).toBe(false);
  });

  it("ошибка: код обязателен и только из словаря страницы; внутренний код воркера не пройдёт", () => {
    for (const c of REBUILD_ERR) expect(ok("rebuild.failed", { rebuildId: "reb-1", code: c }), c).toBe(true);
    expect(REBUILD_ERR.length).toBeGreaterThanOrEqual(6);
    expect(ok("rebuild.failed", { rebuildId: "reb-1" })).toBe(false);
    expect(ok("rebuild.failed", { rebuildId: "reb-1", code: "waiting_capacity" })).toBe(false);
    expect(ok("rebuild.failed", { rebuildId: "reb-1", code: "" })).toBe(false);
  });

  it("лишние поля отсекаются: внутренности воркера в историю не попадают", () => {
    expect(out("rebuild.done", { ...REBUILD_DONE, lease_token: "секрет", listing_text: "текст объявления" })).toEqual(REBUILD_DONE);
    expect(out("rebuild.failed", { ...REBUILD_FAILED, stack: "Error at …" })).toEqual(REBUILD_FAILED);
  });
});

describe("фото: поля событий", () => {
  it("верные записи проходят", () => {
    for (const n of ["render.queued", "render.started", "render.ready"] as const) expect(out(n, RENDER_OK), n).toEqual(RENDER_OK);
    expect(out("render.invalidated", RENDER_INVALIDATED)).toEqual(RENDER_INVALIDATED);
    expect(out("render.failed", RENDER_FAILED)).toEqual(RENDER_FAILED);
  });

  it("версия обязательна у каждого события фото", () => {
    const cases: [UsageEventName, Record<string, unknown>][] = [["render.queued", RENDER_OK], ["render.started", RENDER_OK], ["render.ready", RENDER_OK], ["render.invalidated", RENDER_INVALIDATED], ["render.failed", RENDER_FAILED]];
    for (const [n, d] of cases) {
      expect(ok(n, omit(d, "version")), `${n}: без version`).toBe(false);
      expect(ok(n, { ...d, version: -1 }), `${n}: version < 0`).toBe(false);
      expect(ok(n, { ...d, version: 1_000_001 }), `${n}: version слишком большая`).toBe(false);
    }
  });

  it("«устарело»: причина и прежнее состояние обязательны, состояние — одно из шести", () => {
    expect(ok("render.invalidated", omit(RENDER_INVALIDATED, "cause"))).toBe(false);
    expect(ok("render.invalidated", omit(RENDER_INVALIDATED, "prev_state"))).toBe(false);
    expect(ok("render.invalidated", { ...RENDER_INVALIDATED, prev_state: "broken" })).toBe(false);
    for (const st of ROOM_FOTO_STATES) expect(ok("render.invalidated", { ...RENDER_INVALIDATED, prev_state: st }), st).toBe(true);
    expect(ROOM_FOTO_STATES).toHaveLength(6);
  });

  it("сбой: код причины обязателен и не пустой; «отказ» — только да/нет", () => {
    expect(ok("render.failed", omit(RENDER_FAILED, "reason"))).toBe(false);
    expect(ok("render.failed", { ...RENDER_FAILED, reason: "" })).toBe(false);
    expect(ok("render.failed", { ...RENDER_FAILED, reason: "x".repeat(81) })).toBe(false);
    expect(ok("render.failed", { ...RENDER_FAILED, refusal: "yes" })).toBe(false);
    expect(ok("render.failed", { version: 1, reason: "no_furniture", refusal: true })).toBe(true);
  });

  it("подпись сцены, ключ кадра, исполнитель и стоимость — в пределах", () => {
    expect(ok("render.ready", { ...RENDER_OK, scene_sig: "с пробелом" })).toBe(false);
    expect(ok("render.ready", { ...RENDER_OK, scene_sig: "a".repeat(121) })).toBe(false);
    expect(ok("render.ready", { ...RENDER_OK, frame_key: "с пробелом.jpg" })).toBe(false);
    expect(ok("render.ready", { ...RENDER_OK, frame_key: "a".repeat(201) })).toBe(false);
    expect(ok("render.ready", { ...RENDER_OK, executor: "Salad Cloud" })).toBe(false);
    expect(ok("render.ready", { ...RENDER_OK, cost_rub: -1 })).toBe(false);
    expect(ok("render.ready", { ...RENDER_OK, cost_rub: 100_001 })).toBe(false);
    expect(ok("render.ready", { version: 3, executor: "cache", cost_rub: 0 })).toBe(true);
  });

  it("лишние поля отсекаются", () => {
    expect(out("render.ready", { ...RENDER_OK, room_key: "kitchen-1", job_id: JOB, token: "секрет" })).toEqual(RENDER_OK);
  });
});

describe("запись через usageEvent: плохие поля не пишутся, хорошие — пишутся ровно теми полями", () => {
  it("пересборка: три события одной пересборки лежат в журнале задания по порядку", async () => {
    await usageEvent("rebuild.started", { jobId: JOB, detail: REBUILD_STARTED, at: T0 });
    await usageEvent("rebuild.done", { jobId: JOB, detail: REBUILD_DONE, at: new Date(T0.getTime() + 1000) });
    await usageEvent("rebuild.failed", { jobId: JOB, detail: REBUILD_FAILED, at: new Date(T0.getTime() + 2000) });
    expect(usageStats.failed).toBe(0);
    expect(store.rows.map((r) => r.event)).toEqual(["rebuild.started", "rebuild.done", "rebuild.failed"]);
    expect(store.rows.every((r) => r.jobId === JOB && r.partnerId === "p1" && r.channel === "lk")).toBe(true);
    expect(store.rows[1]!.meta).toEqual(REBUILD_DONE);
  });

  it("фото: комната идёт колонкой, поля события — в meta", async () => {
    await usageEvent("render.ready", { jobId: JOB, roomKey: "kitchen-1", detail: RENDER_OK, at: T0 });
    expect(usageStats.failed).toBe(0);
    expect(store.rows[0]).toMatchObject({ event: "render.ready", jobId: JOB, roomKey: "kitchen-1", meta: RENDER_OK });
  });

  it("запись без обязательного поля или с недопустимым значением отбрасывается и считается сбоем записи, работу не ломает", async () => {
    await usageEvent("rebuild.failed", { jobId: JOB, detail: { rebuildId: "reb-1", code: "waiting_capacity" }, at: T0 });
    await usageEvent("rebuild.done", { jobId: JOB, detail: { rebuildId: "reb-1" }, at: T0 });
    await usageEvent("render.failed", { jobId: JOB, roomKey: "kitchen-1", detail: { version: 7 }, at: T0 });
    await usageEvent("render.invalidated", { jobId: JOB, detail: { version: 7, cause: "edit_room", prev_state: "broken" }, at: T0 });
    expect(store.rows).toHaveLength(0);
    expect(usageStats.failed).toBe(4);
    expect(usageStats.lastError).toBe("bad_detail:render.invalidated");
  });
});
