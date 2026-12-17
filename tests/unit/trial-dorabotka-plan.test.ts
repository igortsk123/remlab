import { promises as fs } from "node:fs";
import os from "node:os";
import path from "node:path";
import { PgDialect } from "drizzle-orm/pg-core";
import type { SQL } from "drizzle-orm";
import { afterAll, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import { PLAN_NAME_RE, planPath, planVersionName } from "@/lib/trial/storage";
import { trialPlanUploadIn } from "@/contracts/trial";

// «Поправить рамкой» на /try (Z44, К5): план версии после доработки и «Перечитать». Файл версии `<id>.plan.v<N>.json` лежит рядом с текущим
// и исходным и их не трогает; «Принять» переносит его в оба — тогда все читатели плана (3D, воркер «Подтвердить» и пересборки, страница владельца)
// видят ДОРАБОТАННЫЙ план без правок в самих читателях. «Перечитать» закрыто, когда принята доработка. База и дерево файлов — заглушки.
const ID = "A".repeat(22);
const OTHER = "B".repeat(22);
const PLAN = (tag: string) => JSON.stringify({ version: 1, levels: [{ id: "L1", walls: [{ tag }] }] });
const job: { status: string; alive: boolean } = { status: "done", alive: true };
const state: { tableOn: boolean; accepted: number; asked: string[] } = { tableOn: true, accepted: 0, asked: [] };

const fakeTx = { execute: async (query: SQL) => { state.asked.push(new PgDialect().sqlToQuery(query).sql); return []; } };
vi.mock("@/lib/db", () => ({ db: () => ({ transaction: async (cb: (tx: unknown) => unknown) => cb(fakeTx) }) }));
vi.setConfig({ testTimeout: 30_000 });
vi.mock("@/lib/trial/sql", async (orig) => {
  const m = await orig<typeof import("@/lib/trial/sql")>();
  return { ...m, rows: async () => [{ ...job }] };
});
vi.mock("@/lib/trial/repo-rebuild", async (orig) => {
  const m = await orig<typeof import("@/lib/trial/repo-rebuild")>();
  const dialect = new PgDialect();
  const q = async (_tx: unknown, query: SQL): Promise<unknown[]> => {
    const text = dialect.sqlToQuery(query).sql;
    state.asked.push(text);
    if (text.includes("to_regclass")) return [{ ok: state.tableOn }];
    if (text.includes("trial_dorabotki")) return [{ n: state.accepted }];
    if (text.includes("from trial_jobs")) return [{ status: "done", bundle_version: 2, has_source: true, past_term: false }];
    if (text.includes("from trial_rebuilds") && text.includes("request_id")) return [];
    if (text.includes("from trial_rebuilds")) return [];
    return [{ id: "r1" }];
  };
  return { ...m, q };
});

let dir = "";
beforeAll(async () => { dir = await fs.mkdtemp(path.join(os.tmpdir(), "z44-plan-")); });
afterAll(async () => { await fs.rm(dir, { recursive: true, force: true }); });
beforeEach(() => { job.status = "done"; job.alive = true; state.tableOn = true; state.accepted = 0; state.asked = []; });

describe("имя файла версии плана", () => {
  it("`<id>.plan.v<N>.json` — свой формат; путь только внутри папки; нули, нечисла и лишнее — нет", () => {
    expect(planVersionName(ID, 3)).toBe(`${ID}.plan.v3.json`);
    expect(PLAN_NAME_RE.test(`${ID}.plan.v3.json`)).toBe(true);
    for (const bad of [`${ID}.plan.v0.json`, `${ID}.plan.v01.json`, `${ID}.plan.vx.json`, `${ID}.plan.v1.json.part`, `${ID}.plan.v1000000.json`, `${ID}.plan.v-1.json`, `x.plan.v1.json`]) {
      expect(PLAN_NAME_RE.test(bad), bad).toBe(false);
    }
    expect(planPath("/d", ID, 2)).toBe(`/d/${ID}.plan.v2.json`);
    expect(planPath("/d", "../etc/passwd", 2)).toBeNull();
    expect(planPath("/d", ID, 0)).toBeNull();
    expect(planPath("/d", ID)).toBe(`/d/${ID}.plan.json`);   // прежние имена на месте
    expect(planPath("/d", ID, true)).toBe(`/d/${ID}.plan-orig.json`);
  });

  it("воркер шлёт версию числом ≥1; без неё — как раньше", () => {
    const base = { id: ID, plan: JSON.parse(PLAN("x")) };
    expect(trialPlanUploadIn.safeParse({ ...base, version: 2 }).success).toBe(true);
    expect(trialPlanUploadIn.safeParse(base).success).toBe(true);
    for (const v of [0, -1, 1.5, "2", 1_000_000]) expect(trialPlanUploadIn.safeParse({ ...base, version: v }).success, String(v)).toBe(false);
  });
});

describe("план показанной версии: «Принять» переносит доработанный план читателям", () => {
  it("до решения текущий и исходный прежние; после «Принять» — все читатели видят доработанный", async () => {
    const P = await import("@/lib/trial/repo-plan");
    expect(await P.savePlan(ID, PLAN("agent"), dir)).toEqual({ ok: true });
    expect(await P.savePlanVersion(ID, 1, PLAN("dorabotka-1"), dir)).toEqual({ ok: true });
    expect(await P.readPlanVersionText(ID, 1, dir)).toContain("dorabotka-1");
    for (const t of [await P.readPlanText(ID, dir), await P.readOrigPlanText(ID, dir)]) expect(t).toContain("agent");
    expect(await P.acceptPlanVersion(ID, 1, dir)).toEqual({ ok: true });
    for (const t of [await P.readPlanText(ID, dir), await P.readOrigPlanText(ID, dir)]) expect(t).toContain("dorabotka-1");
    const f = await P.readPlan(ID, dir);
    expect(await f!.handle.readFile({ encoding: "utf8" })).toContain("dorabotka-1");
    await f!.handle.close();
    expect(await P.hasPlan(ID, dir)).toBe(true);
  });

  it("вторая доработка поверх принятой: первая цела, принятый план — вторая версия; повтор «Принять» безвреден", async () => {
    const P = await import("@/lib/trial/repo-plan");
    await P.savePlanVersion(ID, 2, PLAN("dorabotka-2"), dir);
    expect(await P.readPlanVersionText(ID, 1, dir)).toContain("dorabotka-1");   // версия 1 — на месте
    expect(await P.acceptPlanVersion(ID, 2, dir)).toEqual({ ok: true });
    expect(await P.acceptPlanVersion(ID, 2, dir)).toEqual({ ok: true });
    expect(await P.readOrigPlanText(ID, dir)).toContain("dorabotka-2");
    expect(await P.readPlanText(ID, dir)).toContain("dorabotka-2");
  });

  it("«Вернуть»/«Отменить» файлов плана не трогают: текущий остаётся прежним, версия лежит отдельно", async () => {
    const P = await import("@/lib/trial/repo-plan");
    await P.savePlan(OTHER, PLAN("agent"), dir);
    await P.savePlanVersion(OTHER, 1, PLAN("dorabotka-1"), dir);
    expect(await P.readPlanText(OTHER, dir)).toContain("agent");
    expect(await P.readOrigPlanText(OTHER, dir)).toContain("agent");
  });

  it("нет файла версии — «Принять» отказывает и ничего не меняет; снятое задание — версию не берём", async () => {
    const P = await import("@/lib/trial/repo-plan");
    expect(await P.acceptPlanVersion(OTHER, 7, dir)).toEqual({ ok: false, error: "no_version" });
    expect(await P.readPlanText(OTHER, dir)).toContain("agent");
    job.alive = false;
    expect(await P.savePlanVersion(OTHER, 2, PLAN("x"), dir)).toEqual({ ok: false, error: "expired" });
    expect(await P.readPlanVersionText(OTHER, 2, dir)).toBeNull();
  });
});

describe("«Перечитать» закрыто, когда принята доработка", () => {
  it("принята → 409 `dorabotka_prinyata`, очередь не тронута; не принята → ставится как раньше", async () => {
    const { askReparse } = await import("@/lib/trial/repo-reparse");
    state.accepted = 1;
    expect(await askReparse(ID, "reparse-0001")).toEqual({ ok: false, status: 409, error: "dorabotka_prinyata" });
    expect(state.asked.some((t) => t.startsWith("insert"))).toBe(false);
    state.accepted = 0;
    const ok = await askReparse(ID, "reparse-0002");
    expect(ok).toMatchObject({ ok: true, repeated: false });
  });

  it("таблицы доработок ещё нет (до К4) — доработок нет, «Перечитать» работает как раньше", async () => {
    const { askReparse, dorabotkaPrinyata } = await import("@/lib/trial/repo-reparse");
    state.tableOn = false;
    state.accepted = 5;   // даже если бы запрос дошёл — до таблицы не доходим
    expect(await dorabotkaPrinyata({} as never, ID)).toBe(false);
    expect(await askReparse(ID, "reparse-0003")).toMatchObject({ ok: true });
    expect(state.asked.some((t) => t.includes("from trial_dorabotki"))).toBe(false);
  });
});
