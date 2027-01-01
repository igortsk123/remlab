import { describe, expect, it } from "vitest";

import { parsePipelineEvent, type PipelineEvent } from "@/contracts/catalog-pipeline-event";
import {
  applyEvent,
  currentObjectId,
  currentStage,
  emptyOrderState,
  findGaps,
  isStageDone,
  linkReplacement,
  originalsOf,
  replayEvents,
  type ObjectOrderState,
  type ReplacementLinks,
} from "@/lib/usage/pipeline-order";

// Z4130 (№1042): порядок событий. Этапы условные; настоящие названия даёт №1001. Равное место — этапы параллельны (планировка и 3D).
const RANKS = { source_chosen: 1, planirovka_gotova: 2, model_3d: 2, mebel_rasstavlena: 3, tur_opublikovan: 4 } as const;
const R = RANKS as Record<string, number>;

let seq = 0;
function ev(p: { stage: string } & Partial<Record<string, unknown>>): PipelineEvent {
  const failed = p.result === "failed" || p.result === "refused";
  return parsePipelineEvent({
    eventId: `e${++seq}`,
    source: "n5",
    objectId: "kv-1",
    version: 1,
    attempt: 1,
    at: "2027-01-01T10:00:00Z",
    previousStage: null,
    result: "ok",
    reason: failed ? "сбой" : null,
    ...p,
  });
}

function run(events: readonly PipelineEvent[], links: ReplacementLinks = {}, objectId = "kv-1"): ObjectOrderState {
  let s = emptyOrderState(objectId);
  for (const e of events) s = applyEvent(s, e, R, links).state;
  return s;
}

describe("порядок событий конвейера (№1042)", () => {
  it("по порядку: каждый этап двигает «текущий» вперёд, пропусков нет", () => {
    let s = emptyOrderState("kv-1");
    expect(currentStage(s, R)).toBeNull();
    for (const stage of ["source_chosen", "planirovka_gotova", "mebel_rasstavlena", "tur_opublikovan"]) {
      const r = applyEvent(s, ev({ stage }), R);
      expect(r.verdict).toBe("applied");
      s = r.state;
      expect(currentStage(s, R)).toBe(stage);
    }
    expect(findGaps(s, R)).toEqual({ missingStages: ["model_3d"], missingAttempts: [] });
    expect(s.version).toBe(1);
  });

  it("повторная доставка того же события: «duplicate», состояние то же самое", () => {
    const e = ev({ stage: "planirovka_gotova" });
    const a = applyEvent(emptyOrderState("kv-1"), e, R);
    const b = applyEvent(a.state, e, R);
    expect(b.verdict).toBe("duplicate");
    expect(b.state).toEqual(a.state);
    expect(b.state.keys).toHaveLength(1);
  });

  it("запоздавший ранний этап записывается, но «текущий» не возвращается назад и пропуск закрывается", () => {
    const plan = ev({ stage: "planirovka_gotova" });
    const src = ev({ stage: "source_chosen" });
    const a = applyEvent(emptyOrderState("kv-1"), plan, R);
    expect(findGaps(a.state, R).missingStages).toEqual(["source_chosen"]);
    const b = applyEvent(a.state, src, R);
    expect(b.verdict).toBe("late_stage");
    expect(currentStage(b.state, R)).toBe("planirovka_gotova");
    expect(isStageDone(b.state, "source_chosen")).toBe(true);
    expect(findGaps(b.state, R).missingStages).toEqual([]);
  });

  it("пропуск обнаруживается: нет события этапа раньше готового; нет попытки между пришедшими", () => {
    const s = run([ev({ stage: "source_chosen" }), ev({ stage: "tur_opublikovan" })]);
    expect(findGaps(s, R).missingStages).toEqual(["model_3d", "planirovka_gotova", "mebel_rasstavlena"]);
    const t = run([ev({ stage: "model_3d", result: "failed", attempt: 1 }), ev({ stage: "model_3d", result: "failed", attempt: 4 })]);
    expect(findGaps(t, R).missingAttempts).toEqual([
      { stage: "model_3d", attempt: 2 },
      { stage: "model_3d", attempt: 3 },
    ]);
    const u = run([ev({ stage: "model_3d", attempt: 2 }), ev({ stage: "model_3d", attempt: 1, result: "failed" }), ev({ stage: "model_3d", attempt: 3, result: "failed" })]);
    expect(findGaps(u, R).missingAttempts).toEqual([]);
  });

  it("старая версия не отменяет новую; новая версия начинает этапы заново", () => {
    const v1 = ev({ stage: "tur_opublikovan", version: 1 });
    const v2 = ev({ stage: "source_chosen", version: 2 });
    const late1 = ev({ stage: "mebel_rasstavlena", version: 1 });
    const a = applyEvent(emptyOrderState("kv-1"), v1, R);
    const b = applyEvent(a.state, v2, R);
    expect(b.state.version).toBe(2);
    expect(currentStage(b.state, R)).toBe("source_chosen");
    expect(isStageDone(b.state, "tur_opublikovan")).toBe(false);
    const c = applyEvent(b.state, late1, R);
    expect(c.verdict).toBe("stale_version");
    expect(c.state.version).toBe(2);
    expect(currentStage(c.state, R)).toBe("source_chosen");
    expect(isStageDone(c.state, "mebel_rasstavlena")).toBe(false);
    expect(c.state.attempts).toEqual(b.state.attempts);
  });

  it("готовое не откатывается: «не вышло» после «готово» — no_regress; «готово» после «не вышло» принимается; выше попытка — заменяет, не выше — stale_attempt", () => {
    const ok = ev({ stage: "model_3d", attempt: 1 });
    const bad = ev({ stage: "model_3d", attempt: 2, result: "failed" });
    const a = applyEvent(applyEvent(emptyOrderState("kv-1"), ok, R).state, bad, R);
    expect(a.verdict).toBe("no_regress");
    expect(isStageDone(a.state, "model_3d")).toBe(true);
    // наоборот: сначала «не вышло» (попытка 2), потом «готово» (попытка 1) — готовое всё равно принимается
    const b = applyEvent(applyEvent(emptyOrderState("kv-1"), bad, R).state, ok, R);
    expect(b.verdict).toBe("applied");
    expect(isStageDone(b.state, "model_3d")).toBe(true);
    // повтор того же рода: новее заменяет, не новее — нет
    const f1 = ev({ stage: "model_3d", attempt: 1, result: "failed" });
    const f3 = ev({ stage: "model_3d", attempt: 3, result: "failed" });
    const f2 = ev({ stage: "model_3d", attempt: 2, result: "failed" });
    let s = run([f1, f3]);
    expect(s.stages.model_3d?.attempt).toBe(3);
    const r = applyEvent(s, f2, R);
    expect(r.verdict).toBe("stale_attempt");
    expect(r.state.stages.model_3d?.attempt).toBe(3);
    s = r.state;
    expect(applyEvent(s, ev({ stage: "model_3d", attempt: 3, result: "failed" }), R).verdict).toBe("stale_attempt");
  });

  it("TG 2000: готовая планировка не зависит от 3D — сбой и повторный сбой 3D её не отменяют", () => {
    const s = run([
      ev({ stage: "planirovka_gotova", source: "n5" }),
      ev({ stage: "model_3d", source: "n2", result: "failed", attempt: 1 }),
      ev({ stage: "model_3d", source: "n2", result: "failed", attempt: 2 }),
    ]);
    expect(isStageDone(s, "planirovka_gotova")).toBe(true);
    expect(isStageDone(s, "model_3d")).toBe(false);
    expect(currentStage(s, R)).toBe("planirovka_gotova");
    // 3D потом собрался — планировка осталась готовой; сами этапы хранятся отдельно
    const t = run([...[ev({ stage: "planirovka_gotova" })], ev({ stage: "model_3d", attempt: 3 })]);
    expect(isStageDone(t, "planirovka_gotova") && isStageDone(t, "model_3d")).toBe(true);
    // без мебели планировка всё равно готова: этап мебели не нужен для готовности планировки
    expect(isStageDone(run([ev({ stage: "planirovka_gotova" })]), "mebel_rasstavlena")).toBe(false);
  });

  it("любой порядок прихода — одно и то же состояние (все перестановки)", () => {
    const events = [
      ev({ stage: "source_chosen" }),
      ev({ stage: "planirovka_gotova", attempt: 1, result: "failed" }),
      ev({ stage: "planirovka_gotova", attempt: 2 }),
      ev({ stage: "model_3d", attempt: 1, result: "failed" }),
      ev({ stage: "tur_opublikovan", version: 1 }),
      ev({ stage: "source_chosen", version: 0 + 1, attempt: 2 }),
    ];
    const dup = events[2] as PipelineEvent;
    const all = [...events, dup];
    const want = run(all);
    const perms = (a: readonly PipelineEvent[]): PipelineEvent[][] => (a.length <= 1 ? [[...a]] : a.flatMap((x, i) => perms([...a.slice(0, i), ...a.slice(i + 1)]).map((p) => [x, ...p])));
    const list = perms(events);
    expect(list).toHaveLength(720);
    for (const p of list) expect(run([...p, dup])).toEqual(want);
    // и с событием новой версии, пришедшим где угодно: итог — состояние новой версии
    const v2 = ev({ stage: "source_chosen", version: 2 });
    const w = run([...all, v2]);
    expect(w.version).toBe(2);
    for (const p of [[v2, ...all], [...all.slice(0, 3), v2, ...all.slice(3)], [...all, v2]]) expect(run(p)).toEqual(w);
  });

  it("замена товара: связь исходный → замена хранится, цепочка и «кто кого заменил» видны; повтор связи ничего не меняет", () => {
    let links: ReplacementLinks = {};
    links = linkReplacement(links, "divan-alfa", "divan-beta");
    const again = linkReplacement(links, "divan-alfa", "divan-beta");
    expect(again).toEqual(links);
    links = linkReplacement(links, "divan-beta", "divan-gamma");
    expect(currentObjectId(links, "divan-alfa")).toBe("divan-gamma");
    expect(currentObjectId(links, "divan-gamma")).toBe("divan-gamma");
    expect(currentObjectId(links, "stol")).toBe("stol");
    expect(originalsOf(links, "divan-gamma")).toEqual(["divan-beta", "divan-alfa"]);
    expect(originalsOf(links, "divan-alfa")).toEqual([]);
    // вход не менялся
    const base: ReplacementLinks = Object.freeze({ a: "b" });
    expect(linkReplacement(base, "b", "c")).toEqual({ a: "b", b: "c" });
    expect(base).toEqual({ a: "b" });
  });

  it("замена: у исходного одна замена, сам собой и круг нельзя, пустой номер нельзя", () => {
    const links = linkReplacement({}, "a", "b");
    expect(() => linkReplacement(links, "a", "c")).toThrow("уже есть замена");
    expect(() => linkReplacement(links, "x", "x")).toThrow("самим собой");
    expect(() => linkReplacement(links, "b", "a")).toThrow("круг");
    expect(() => linkReplacement(linkReplacement(links, "b", "c"), "c", "a")).toThrow("круг");
    expect(() => linkReplacement(links, "", "c")).toThrow("пуст");
    expect(() => linkReplacement(links, "c", "")).toThrow("пуст");
  });

  it("события заменённого товара замену не трогают: «superseded», состояние то же; у замены свой порядок", () => {
    const links = linkReplacement({}, "divan-alfa", "divan-beta");
    const old = ev({ stage: "tur_opublikovan", objectId: "divan-alfa" });
    const r = applyEvent(emptyOrderState("divan-alfa"), old, R, links);
    expect(r.verdict).toBe("superseded");
    expect(r.state).toEqual(emptyOrderState("divan-alfa"));
    const fresh = replayEvents([ev({ stage: "source_chosen", objectId: "divan-beta" }), old], R, links);
    expect(currentStage(fresh.states["divan-beta"] as ObjectOrderState, R)).toBe("source_chosen");
    expect(fresh.verdicts.map((v) => v.verdict)).toEqual(["applied", "superseded"]);
  });

  it("неизвестный этап и чужой объект: этап не выдумывается; объект другого товара — ошибка; вход и ответы не общие", () => {
    const s0 = emptyOrderState("kv-1");
    const unk = applyEvent(s0, ev({ stage: "nevedomyj_etap" }), R);
    expect(unk.verdict).toBe("unknown_stage");
    expect(unk.state).toBe(s0);
    expect(() => applyEvent(s0, ev({ stage: "source_chosen", objectId: "kv-2" }), R)).toThrow("kv-2");
    expect(() => emptyOrderState("")).toThrow();
    const before = JSON.stringify(s0);
    const a = applyEvent(s0, ev({ stage: "source_chosen" }), R).state;
    expect(JSON.stringify(s0)).toBe(before);
    expect(a.stages).not.toBe(s0.stages);
    const b = applyEvent(a, ev({ stage: "planirovka_gotova" }), R).state;
    expect(Object.keys(a.stages)).toEqual(["source_chosen"]);
    expect(a.keys).not.toBe(b.keys);
  });

  it("деньги в порядок не входят (TG 2000): у состояния только поля порядка, замена и повтор расхода не создают", () => {
    const s = run([ev({ stage: "planirovka_gotova" }), ev({ stage: "model_3d", result: "failed" })]);
    expect(Object.keys(s).sort()).toEqual(["attempts", "keys", "objectId", "stages", "version"]);
    for (const rec of Object.values(s.stages)) expect(Object.keys(rec).sort()).toEqual(["at", "attempt", "eventKey", "result"]);
    expect(JSON.stringify(s)).not.toMatch(/charg|balance|spend|cost|money|furniture/i);
  });

  it("«пропущен» (skipped) — этап закрыт и пропуском не считается; «отказано» (refused) — не закрыт", () => {
    const s = run([ev({ stage: "source_chosen", result: "skipped" }), ev({ stage: "planirovka_gotova" }), ev({ stage: "model_3d", result: "refused" })]);
    expect(isStageDone(s, "source_chosen")).toBe(true);
    expect(isStageDone(s, "model_3d")).toBe(false);
    expect(findGaps(s, R).missingStages).toEqual([]);
    expect(currentStage(run([ev({ stage: "source_chosen", result: "skipped" })]), R)).toBe("source_chosen");
  });

  it("разбор пачки: по объектам отдельно, вердикты в порядке прихода", () => {
    const a1 = ev({ stage: "source_chosen", objectId: "kv-1" });
    const b1 = ev({ stage: "source_chosen", objectId: "kv-2" });
    const r = replayEvents([a1, b1, a1, ev({ stage: "planirovka_gotova", objectId: "kv-2" })], R);
    expect(Object.keys(r.states).sort()).toEqual(["kv-1", "kv-2"]);
    expect(r.verdicts.map((v) => v.verdict)).toEqual(["applied", "applied", "duplicate", "applied"]);
    expect(currentStage(r.states["kv-2"] as ObjectOrderState, R)).toBe("planirovka_gotova");
    expect(currentStage(r.states["kv-1"] as ObjectOrderState, R)).toBe("source_chosen");
  });
});
