import { promises as fs } from "node:fs";
import path from "node:path";
import { afterAll, beforeAll, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import type { ObjectReading, PipelineCommandDeps, StageWork } from "@/lib/admin/pipeline-command";
import { ZNAK_STATE, contextOf, decide, stateOf } from "@/lib/admin/pipeline-command";

// Z4163 (план Астры №1008): команда владельца конвейеру — ТОЛЬКО владелец отправляет, повтор не запускает вторую работу.
// Чистая часть (состояние из снимка и открытых работ, решение) — всегда; ручка и журнал — на НАСТОЯЩЕЙ Postgres при TEST_DATABASE_URL (пустая база, db/init целиком).
// «Работа» = принятая строка журнала `pipeline.command` с ok = true: её берёт исполнитель конвейера. Считаем их прямо в базе, не по ответу ручки.

const URL = process.env.TEST_DATABASE_URL;

/** Снимок, сделанный давно (до любых команд теста), и снимок «из будущего» (после любых закрытий). */
const OLD = "2026-01-01T00:00:00.000Z";
const NEW = "2099-01-01T00:00:00.000Z";
type Znaki = ObjectReading["znak"];

function reading(over: Partial<Znaki> = {}, sdelano = OLD): ObjectReading {
  return { znak: { vybor: "ok", zagruzka: "ok", gabarity: "ok", stili: "wip", model: "wait", ...over }, sdelano };
}
const open = (to: StageWork["to"]): StageWork => ({ to, closed: null });
const closed = (outcome: "done" | "failed" | "stopped", at = "2026-06-01T00:00:00.000Z"): StageWork => ({ to: "waiting", closed: { outcome, at } });

describe("состояние и решение по команде — снимок и работы этапов (чисто)", () => {
  it("знак снимка → состояние: ✅ прошёл, ❌ не прошёл, ⏳ в работе, ○ и «не нужна» — не дошёл", () => {
    expect(ZNAK_STATE).toEqual({ ok: "done", fail: "failed", wip: "running", wait: "not_reached", na: "not_reached" });
  });
  it("открытая работа этапа важнее снимка; закрытая — исход закрытия, пока снимок не новее закрытия; потом — снимок", () => {
    const r = reading({ stili: "fail" });
    expect(stateOf(r, "stili", {})).toBe("failed");
    expect(stateOf(r, "stili", { stili: open("waiting") })).toBe("waiting");
    expect(stateOf(r, "stili", { model: open("waiting") })).toBe("failed");
    expect(stateOf(r, "stili", { stili: closed("done") })).toBe("done");
    expect(stateOf(reading({ stili: "fail" }, NEW), "stili", { stili: closed("done") })).toBe("failed");
  });
  it("исходники: повтор этапа — все этапы до него пройдены; «Продолжить» пройденного — всё до следующего; качество — ✅ этапа", () => {
    expect(contextOf(reading({ stili: "fail" }), "stili", {}, "retry")).toEqual({ currentState: "failed", sourcesPresent: true, qualityPassed: false });
    expect(contextOf(reading({ zagruzka: "fail", stili: "fail" }), "stili", {}, "retry").sourcesPresent).toBe(false);
    expect(contextOf(reading({ stili: "wait" }), "gabarity", {}, "continue")).toEqual({ currentState: "done", sourcesPresent: true, qualityPassed: true });
    expect(contextOf(reading({ zagruzka: "fail" }), "gabarity", {}, "continue").sourcesPresent).toBe(false);
  });
  it("«Продолжить» пройденного: следующий этап «не дошёл» — в очередь; в работе, в очереди, остановлен, не прошёл, закрыт, «не нужна» — отказ", () => {
    const c = { command: "continue", stage: "gabarity", seenState: "done" } as const;
    expect(decide(c, reading({ stili: "wait" }), {}).d).toEqual({ ok: true, to: "waiting", stage: "stili" });
    for (const [r, w] of [
      [reading({ stili: "wip" }), {}],
      [reading({ stili: "fail" }), {}],
      [reading({ stili: "ok" }), {}],
      [reading({ stili: "na" }), {}],
      [reading({ stili: "wait" }), { stili: open("waiting") }],
      [reading({ stili: "wait" }), { stili: open("stopped") }],
      [reading({ stili: "wait" }), { stili: closed("failed") }],
    ] as const) {
      expect(decide(c, r, w).d).toMatchObject({ ok: false, code: "not_allowed_from_state" });
    }
  });
});

type Lib = { pc: typeof import("@/lib/admin/pipeline-command"); route: typeof import("@/app/api/admin/pipeline/commands/route") };
let L: Lib;
let pg: ReturnType<typeof postgresT>;
let n = 0;
const initDir = path.join(process.cwd(), "db/init");
const RUN = `z4163${process.pid}${Date.now().toString(36)}`;
const ACTOR = "+7 900 ***-**-67";

/** Новый товар с уникальным номером `<mid>_<внешний>` на каждую проверку — проверки не видят чужих строк журнала. */
const obj = () => `77_${RUN}-${++n}`;
const cmd = (objectId: string, over: Record<string, unknown> = {}) => ({
  commandId: `c-${++n}`,
  objectId,
  stage: "stili",
  command: "retry",
  seenState: "failed",
  reason: null,
  ...over,
});

const owner = (r: ObjectReading | null = reading({ stili: "fail" }), isOwner = true): PipelineCommandDeps => ({
  dopusk: { isAdmin: async () => true, isOwner: () => isOwner, limit: async () => null },
  actor: () => ACTOR,
  read: async () => r,
});
const send = (body: unknown, d: PipelineCommandDeps, headers: Record<string, string> = {}) =>
  L.pc.handlePipelineCommand(new Request("https://x.test/api/admin/pipeline/commands", { method: "POST", headers: { "content-type": "application/json", ...headers }, body: JSON.stringify(body) }), d);
const rows = async (objectId: string) =>
  pg<{ detail: { ok: boolean; to: string | null; key: string; code: string | null } }[]>`select detail from admin_audit_log where action = 'pipeline.command' and detail->>'objectId' = ${objectId} order by id`;
const raboty = async (objectId: string) => (await rows(objectId)).filter((r) => r.detail.ok).length;

describe.skipIf(!URL)("команда владельца конвейеру — только владелец, повтор без второй работы (real postgres)", () => {
  beforeAll(async () => {
    process.env.DATABASE_URL = URL;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 4, onnotice: () => undefined });
    const files = (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort();
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of files) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    L = { pc: await import("@/lib/admin/pipeline-command"), route: await import("@/app/api/admin/pipeline/commands/route") };
  }, 120_000);

  afterAll(async () => {
    if (pg) {
      await pg`delete from admin_audit_log where action like 'pipeline.command%' and detail->>'objectId' like ${`77_${RUN}-%`}`;
      await pg.end();
    }
  });

  it("не владелец и не вошедший — 404, в журнал ничего; чужой сайт — 403; настоящая ручка без входа — 404", async () => {
    const o = obj();
    expect((await send(cmd(o), owner(undefined, false))).status).toBe(404);
    expect((await send(cmd(o), { ...owner(), dopusk: { isAdmin: async () => false, isOwner: () => true, limit: async () => null } })).status).toBe(404);
    expect((await send(cmd(o), owner(), { origin: "https://evil.test" })).status).toBe(403);
    expect(await rows(o)).toHaveLength(0);
    const r = await L.route.POST(new Request("https://x.test/api/admin/pipeline/commands", { method: "POST", body: JSON.stringify(cmd(o)) }));
    expect(r.status).toBe(404);
    expect(await rows(o)).toHaveLength(0);
  });

  it("владелец: «Повторить» не прошедший этап — принято, этап в очереди, в журнале одна работа с «кто»", async () => {
    const o = obj();
    const r = await send(cmd(o), owner());
    expect(r.status).toBe(200);
    expect(await r.json()).toMatchObject({ ok: true, replayed: false, objectId: o, stage: "stili", command: "retry", from: "failed", to: "waiting", toStage: "stili" });
    expect(await raboty(o)).toBe(1);
    const [a] = await pg`select actor from admin_audit_log where action = 'pipeline.command' and detail->>'objectId' = ${o}`;
    expect(a!.actor).toBe(ACTOR);
  });

  it("та же команда второй и третий раз (двойной клик, повтор сети) — прежний ответ с replayed, вторая работа не запускается", async () => {
    const o = obj();
    const c = cmd(o);
    const first = await (await send(c, owner())).json();
    const again = await send(c, owner());
    expect(again.status).toBe(200);
    const b = await again.json();
    expect(b).toMatchObject({ ok: true, replayed: true, to: "waiting" });
    expect({ ...b, replayed: false }).toEqual(first);
    await send(c, owner());
    expect(await rows(o)).toHaveLength(1);
    expect(await raboty(o)).toBe(1);
  });

  it("пять одинаковых команд одновременно — одна работа, один ответ replayed:false", async () => {
    const o = obj();
    const c = cmd(o);
    const out = await Promise.all(Array.from({ length: 5 }, () => send(c, owner()).then((r) => r.json())));
    expect(out.every((x) => x.ok === true && x.to === "waiting")).toBe(true);
    expect(out.filter((x) => x.replayed === false)).toHaveLength(1);
    expect(await raboty(o)).toBe(1);
  });

  it("два «Повторить» с разными номерами одновременно — принят один, второй отказ: работа одна", async () => {
    const o = obj();
    const out = await Promise.all([send(cmd(o), owner()), send(cmd(o), owner())]);
    expect(out.map((r) => r.status).sort()).toEqual([200, 409]);
    expect(await raboty(o)).toBe(1);
  });

  it("«Продолжить» пройденного этапа дважды (новый номер на каждое нажатие, второе окно) и одновременно — одна работа на следующем этапе", async () => {
    const o = obj();
    const r0 = reading({ stili: "wait" });
    const first = await send(cmd(o, { stage: "gabarity", command: "continue", seenState: "done" }), owner(r0));
    expect(await first.json()).toMatchObject({ ok: true, from: "done", to: "waiting", stage: "gabarity", toStage: "stili" });
    const second = await send(cmd(o, { stage: "gabarity", command: "continue", seenState: "done" }), owner(r0));
    expect(second.status).toBe(409);
    expect(await second.json()).toMatchObject({ error: "not_allowed_from_state" });
    expect(await raboty(o)).toBe(1);
    const o2 = obj();
    const out = await Promise.all([1, 2, 3].map(() => send(cmd(o2, { stage: "gabarity", command: "continue", seenState: "done" }), owner(r0))));
    expect(out.map((r) => r.status).sort()).toEqual([200, 409, 409]);
    expect(await raboty(o2)).toBe(1);
  });

  it("«Продолжить», когда следующий этап уже в работе по снимку — отказ, работа не ставится", async () => {
    const o = obj();
    const r = await send(cmd(o, { stage: "gabarity", command: "continue", seenState: "done" }), owner(reading({ stili: "wip" })));
    expect(r.status).toBe(409);
    expect(await raboty(o)).toBe(0);
  });

  it("новый «Повторить» после принятого: с прежним экраном — stale_view; снимок не менялся — работа открыта, второй нет", async () => {
    const o = obj();
    expect((await send(cmd(o), owner())).status).toBe(200);
    const stale = await send(cmd(o), owner());
    expect(stale.status).toBe(409);
    expect(await stale.json()).toMatchObject({ error: "stale_view", replayed: false });
    expect((await send(cmd(o, { seenState: "waiting" }), owner())).status).toBe(400);      // контракт №1007: «Повторить» в очереди не отправляется вовсе
    const stop = await send(cmd(o, { command: "stop", seenState: "waiting", reason: "проверю вручную" }), owner());
    expect(await stop.json()).toMatchObject({ ok: true, from: "waiting", to: "stopped" });
    expect(await raboty(o)).toBe(2);
  });

  const keyOf = (o: string, c: { commandId: string }) => `${o}|${c.commandId}`;      // pipelineCommandKey (контракт №1007)

  it("исполнитель закрыл работу «не прошёл» — новый «Повторить» принимается; закрыть дважды, несуществующее или неизвестным исходом — нельзя", async () => {
    const o = obj();
    const c = cmd(o);
    expect((await send(c, owner())).status).toBe(200);
    expect((await send(cmd(o), owner())).status).toBe(409);
    expect(await L.pc.closePipelineCommand(o, keyOf(o, c), "bogus" as "done", "исполнитель")).toBe(false);
    expect(await L.pc.closePipelineCommand(o, keyOf(o, c), "failed", "исполнитель", "этап снова не прошёл")).toBe(true);
    expect(await L.pc.closePipelineCommand(o, keyOf(o, c), "failed", "исполнитель")).toBe(false);
    expect(await L.pc.closePipelineCommand(o, `${o}|нет-такой`, "failed", "исполнитель")).toBe(false);
    expect((await send(cmd(o), owner())).status).toBe(200);
    expect(await raboty(o)).toBe(2);
  });

  it("закрыта «прошёл», а снимок старый (ещё «не прошёл») — второй «Повторить» НЕ принимается; новый снимок — решает он", async () => {
    const o = obj();
    const c = cmd(o);
    expect((await send(c, owner())).status).toBe(200);
    expect(await L.pc.closePipelineCommand(o, keyOf(o, c), "done", "исполнитель")).toBe(true);
    const again = await send(cmd(o), owner(reading({ stili: "fail" }, OLD)));
    expect(again.status).toBe(409);
    expect(await again.json()).toMatchObject({ error: "stale_view" });
    expect(await raboty(o)).toBe(1);
    expect((await send(cmd(o), owner(reading({ stili: "fail" }, NEW)))).status).toBe(200);
    expect(await raboty(o)).toBe(2);
  });

  it("новая команда этапа заменяет прежнюю: закрыть заменённую нельзя, закрытие последней возвращает этап снимку только после нового снимка", async () => {
    const o = obj();
    const a = cmd(o);
    expect((await send(a, owner())).status).toBe(200);
    const b = cmd(o, { command: "stop", seenState: "waiting", reason: "сниму" });
    expect((await send(b, owner())).status).toBe(200);
    expect(await L.pc.closePipelineCommand(o, keyOf(o, a), "done", "исполнитель")).toBe(false);
    expect(await L.pc.closePipelineCommand(o, keyOf(o, b), "stopped", "исполнитель")).toBe(true);
    const cont = await send(cmd(o, { command: "continue", seenState: "stopped" }), owner());
    expect(await cont.json()).toMatchObject({ ok: true, from: "stopped", to: "waiting" });
    expect(await raboty(o)).toBe(3);
  });

  it("тот же номер команды с другим содержимым — 409 key_reused, в журнал не пишется; тот же номер у другого товара — своя команда", async () => {
    const o = obj();
    const c = cmd(o);
    await send(c, owner());
    const r = await send({ ...c, command: "review", reason: "другое" }, owner());
    expect(r.status).toBe(409);
    expect(await r.json()).toMatchObject({ error: "key_reused" });
    expect(await rows(o)).toHaveLength(1);
    const o2 = obj();
    const other = await send({ ...c, objectId: o2 }, owner());
    expect(await other.json()).toMatchObject({ ok: true, replayed: false, objectId: o2 });
  });

  it("отказ пишется в журнал и на повтор даёт тот же отказ; неверное тело — 400; нет товара — 404", async () => {
    const o = obj();
    const c = cmd(o, { stage: "gabarity", command: "continue", seenState: "done" });
    const bad = await send(c, owner(reading({ zagruzka: "fail", stili: "wait" })));
    expect(bad.status).toBe(409);
    expect(await bad.json()).toMatchObject({ error: "sources_missing", replayed: false });
    expect(await (await send(c, owner(reading({ zagruzka: "fail", stili: "wait" })))).json()).toMatchObject({ error: "sources_missing", replayed: true });
    expect((await rows(o)).map((r) => r.detail.ok)).toEqual([false]);
    const o2 = obj();
    expect((await send({ ...cmd(o2), extra: 1 }, owner())).status).toBe(400);
    expect((await send(cmd(o2, { command: "stop", seenState: "running" }), owner())).status).toBe(400);      // остановка без причины
    expect((await send(cmd(o2), owner(null))).status).toBe(404);
    expect(await rows(o2)).toHaveLength(0);
  });

  // ── круг 2 (возврат p17: выжившие поломки) ─────────────────────────────────────────────

  it("закрытие работы ОДНОГО этапа не засчитывается за другой этап того же товара: две работы на разных этапах, закрыта одна — вторая остаётся открытой (P25)", async () => {
    const o = obj();
    const r0 = reading({ stili: "fail", model: "wip" });
    const a = cmd(o);                                                                                  // «Повторить» этап stili → в очереди
    const b = cmd(o, { stage: "model", command: "stop", seenState: "running", reason: "остановлю вручную" });   // «Остановить» этап model → остановлен
    expect((await send(a, owner(r0))).status).toBe(200);
    expect(await (await send(b, owner(r0))).json()).toMatchObject({ ok: true, from: "running", to: "stopped", toStage: "model" });
    expect(await L.pc.closePipelineCommand(o, keyOf(o, a), "failed", "исполнитель")).toBe(true);     // закрыт stili, model не трогали
    // model по-прежнему остановлен (работа открыта): «Продолжить» с экрана «остановлен» принимается; если бы закрытие stili засчиталось и за model, этап «не прошёл» — stale_view
    const cont = await send(cmd(o, { stage: "model", command: "continue", seenState: "stopped" }), owner(r0));
    expect(cont.status).toBe(200);
    expect(await cont.json()).toMatchObject({ ok: true, from: "stopped", to: "waiting", toStage: "model" });
    // и закрытие model — своё: исход stopped закрывается отдельно, закрытие stili на него не повлияло
    expect(await L.pc.closePipelineCommand(o, keyOf(o, b), "stopped", "исполнитель")).toBe(false);      // заменена «Продолжить» той же модели
    expect(await raboty(o)).toBe(3);
  });

  it("предыдущий этап «в работе» — НЕ исходник: повтор этапа при таком снимке отказ sources_missing, работа не ставится (P12)", async () => {
    const o = obj();
    const r = reading({ gabarity: "wip", stili: "fail" });
    expect(contextOf(r, "stili", {}, "retry").sourcesPresent).toBe(false);
    expect(contextOf(reading({ gabarity: "wait", stili: "fail" }), "stili", {}, "retry").sourcesPresent).toBe(false);
    expect(contextOf(reading({ gabarity: "ok", stili: "fail" }), "stili", {}, "retry").sourcesPresent).toBe(true);
    const res = await send(cmd(o), owner(r));
    expect(res.status).toBe(409);
    expect(await res.json()).toMatchObject({ error: "sources_missing", replayed: false });
    expect(await raboty(o)).toBe(0);
    expect((await rows(o)).map((x) => x.detail.ok)).toEqual([false]);
  });

  it("пять закрытий одной работы одновременно — одно закрытие: одна строка «закрыто», четыре отказа (P06)", async () => {
    const o = obj();
    const c = cmd(o);
    expect((await send(c, owner())).status).toBe(200);
    const out = await Promise.all(Array.from({ length: 5 }, () => L.pc.closePipelineCommand(o, keyOf(o, c), "done", "исполнитель")));
    expect(out.filter(Boolean)).toHaveLength(1);
    const [z] = await pg`select count(*)::int as n from admin_audit_log where action = 'pipeline.command.closed' and detail->>'objectId' = ${o}`;
    expect(z!.n).toBe(1);
  });

  it("тот же номер команды, а отличается одно: что видел владелец ИЛИ причина — каждый раз 409 key_reused, в журнал не пишется (P20, P21)", async () => {
    const o = obj();
    const r0 = reading({ stili: "wip" });
    const c = cmd(o, { command: "stop", seenState: "running", reason: "причина один" });
    expect((await send(c, owner(r0))).status).toBe(200);
    // отличается только seenState (остановить можно и из очереди — тело верное, номер прежний)
    const seen = await send({ ...c, seenState: "waiting" }, owner(r0));
    expect(seen.status).toBe(409);
    expect(await seen.json()).toMatchObject({ error: "key_reused" });
    // отличается только причина
    const why = await send({ ...c, reason: "причина два" }, owner(r0));
    expect(why.status).toBe(409);
    expect(await why.json()).toMatchObject({ error: "key_reused" });
    // сама команда без изменений — по-прежнему тот же ответ
    expect(await (await send(c, owner(r0))).json()).toMatchObject({ ok: true, replayed: true });
    expect(await rows(o)).toHaveLength(1);
  });
});
