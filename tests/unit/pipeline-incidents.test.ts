import { describe, expect, it } from "vitest";
import type { PipelineEvent } from "@/contracts/catalog-pipeline-event";
import {
  buildIncidentId,
  buildIncidents,
  incidentCounts,
  incidentsOfProduct,
  parseIncidentRecord,
  type IncidentRecord,
  type ReviewHandoff,
} from "@/lib/admin/pipeline-incidents";

// №1009 (Z4164): инцидент связан с товаром, причиной, ответственным и результатом разбора. Чистые функции, без базы.
let n = 0;
const P1 = "7_abc";
const P2 = "9_xyz";
const t = (min: number) => `2027-01-02T10:${String(min).padStart(2, "0")}:00Z`;
const ev = (over: Partial<PipelineEvent> & Pick<PipelineEvent, "stage" | "result" | "at">): PipelineEvent => {
  n++;
  const bad = over.result === "failed" || over.result === "refused";
  return { eventId: `e${String(n).padStart(3, "0")}`, source: "n7", objectId: P1, version: 1, attempt: 1, previousStage: null, reason: bad ? "photo_not_cut" : null, ...over };
};
const rec = (over: Partial<IncidentRecord> & Pick<IncidentRecord, "recordId" | "incidentId" | "at" | "kind">): IncidentRecord => ({ by: "+7 999 ***-**-01", outcome: null, note: null, ...over });
const review = (over: Partial<ReviewHandoff> & Pick<ReviewHandoff, "commandId" | "at">): ReviewHandoff => ({ objectId: P1, stage: "model", command: "review", reason: "на разбор", by: "+7 999 ***-**-01", ...over });

describe("pipeline-incidents: открытие, товар, причина", () => {
  it("неудача этапа открывает инцидент: товар, магазин, этап, причина (с разбором кода), откуда и когда", () => {
    const e = ev({ stage: "model", result: "failed", at: t(1), reason: "photo_not_cut" });
    const { incidents, rejected } = buildIncidents([e]);
    expect(rejected).toEqual([]);
    expect(incidents).toHaveLength(1);
    const i = incidents[0]!;
    expect(i).toMatchObject({ objectId: P1, mid: 7, stage: "model", reason: "photo_not_cut", state: "open", owner: null, handoff: null, resolution: null, failedAttempts: 1 });
    expect(i.incidentId).toBe(buildIncidentId(P1, "model", e.eventId));
    expect(i.reasonCode).toMatchObject({ base: "photo_not_cut", kind: "ledger" });
    expect(i.opened).toMatchObject({ at: t(1), eventId: e.eventId, source: "n7", result: "failed" });
  });

  it("отказ правила (refused) тоже инцидент; причина не из справочника сохраняется как есть, kind unknown", () => {
    const { incidents } = buildIncidents([ev({ stage: "stili", result: "refused", at: t(1), reason: "нет исходников" })]);
    expect(incidents[0]).toMatchObject({ reason: "нет исходников", opened: { result: "refused" } });
    expect(incidents[0]!.reasonCode.kind).toBe("unknown");
  });

  it("выполненный шаг и пропущенный шаг инцидента не открывают; номер не вида mid_внешний — mid null", () => {
    const { incidents } = buildIncidents([ev({ stage: "read", result: "ok", at: t(1) }), ev({ stage: "stili", result: "skipped", at: t(2) })]);
    expect(incidents).toEqual([]);
    expect(buildIncidents([ev({ stage: "model", result: "failed", at: t(1), objectId: "p-1" })]).incidents[0]!.mid).toBeNull();
  });

  it("повторные неудачи одного этапа — ОДИН инцидент: причина открытия — первая, последняя причина отдельно, число неудач", () => {
    const { incidents } = buildIncidents([
      ev({ stage: "model", result: "failed", attempt: 1, at: t(1), reason: "первая причина" }),
      ev({ stage: "model", result: "failed", attempt: 2, at: t(5), reason: "вторая причина" }),
      ev({ stage: "model", result: "refused", attempt: 3, at: t(9), reason: "третья причина" }),
    ]);
    expect(incidents).toHaveLength(1);
    expect(incidents[0]).toMatchObject({ reason: "первая причина", lastReason: "третья причина", failedAttempts: 3 });
  });

  it("неудачи РАЗНЫХ этапов и РАЗНЫХ товаров — отдельные инциденты, список по времени открытия", () => {
    const { incidents } = buildIncidents([
      ev({ stage: "model", result: "failed", at: t(9), objectId: P2 }),
      ev({ stage: "read", result: "failed", at: t(1) }),
      ev({ stage: "model", result: "failed", at: t(5) }),
    ]);
    expect(incidents.map((i) => [i.objectId, i.stage])).toEqual([[P1, "read"], [P1, "model"], [P2, "model"]]);
    expect(incidentsOfProduct(incidents, P1).map((i) => i.stage)).toEqual(["read", "model"]);
    expect(incidentsOfProduct(incidents, "нет такого")).toEqual([]);
  });
});

describe("pipeline-incidents: закрытие само и человеком", () => {
  it("этап потом выполнился — инцидент закрыт результатом recovered (без автора); неудача после выполнения — НОВЫЙ инцидент", () => {
    const { incidents } = buildIncidents([
      ev({ stage: "model", result: "failed", at: t(1) }),
      ev({ stage: "model", result: "ok", at: t(3) }),
      ev({ stage: "model", result: "failed", at: t(7), reason: "снова" }),
    ]);
    expect(incidents).toHaveLength(2);
    expect(incidents[0]).toMatchObject({ state: "resolved", resolution: { outcome: "recovered", at: t(3), by: null, note: null } });
    expect(incidents[1]).toMatchObject({ state: "open", reason: "снова", resolution: null });
    expect(incidents[0]!.incidentId).not.toBe(incidents[1]!.incidentId);
  });

  it("пропущенный шаг (skipped) внутри полосы её не закрывает", () => {
    const { incidents } = buildIncidents([
      ev({ stage: "model", result: "failed", at: t(1) }),
      ev({ stage: "model", result: "skipped", at: t(2) }),
    ]);
    expect(incidents[0]!.state).toBe("open");
  });

  it("человек закрыл: результат разбора, кто и когда, пояснение; закрытие раньше выполненного шага побеждает", () => {
    const e = ev({ stage: "model", result: "failed", at: t(1) });
    const id = buildIncidentId(P1, "model", e.eventId);
    const { incidents } = buildIncidents(
      [e, ev({ stage: "model", result: "ok", at: t(30) })],
      [rec({ recordId: "r1", incidentId: id, at: t(10), kind: "resolve", outcome: "fixed", by: "аня", note: "перекрасили" })],
    );
    expect(incidents[0]).toMatchObject({ state: "resolved", resolution: { outcome: "fixed", at: t(10), by: "аня", note: "перекрасили" } });
  });
});

describe("pipeline-incidents: ответственный и разбор", () => {
  const e = ev({ stage: "model", result: "failed", at: t(1) });
  const id = buildIncidentId(P1, "model", e.eventId);

  it("«взял в работу» делает ответственным и переводит на разбор; при двух взявших ответственный — последний", () => {
    const { incidents } = buildIncidents([e], [
      rec({ recordId: "r2", incidentId: id, at: t(8), kind: "take", by: "боря" }),
      rec({ recordId: "r1", incidentId: id, at: t(4), kind: "take", by: "аня" }),
    ]);
    expect(incidents[0]).toMatchObject({ state: "in_review", owner: { by: "боря", at: t(8) }, resolution: null });
    expect(incidentCounts(incidents)).toEqual({ total: 1, open: 0, in_review: 1, resolved: 0, unowned: 0 });
  });

  it("передача на разбор (команда review) переводит инцидент на разбор, но ответственного не назначает", () => {
    const { incidents, rejected } = buildIncidents([e], [], [review({ commandId: "c1", at: t(3), reason: "странные цвета" })]);
    expect(rejected).toEqual([]);
    expect(incidents[0]).toMatchObject({ state: "in_review", owner: null, handoff: { commandId: "c1", by: "+7 999 ***-**-01", at: t(3), reason: "странные цвета" } });
    expect(incidentCounts(incidents).unowned).toBe(1);
  });

  it("передача на разбор другого этапа или другого товара к этому инциденту не липнет и не теряется молча", () => {
    const { incidents, rejected } = buildIncidents([e], [], [review({ commandId: "c1", at: t(3), stage: "stili" }), review({ commandId: "c2", at: t(3), objectId: P2 })]);
    expect(incidents[0]!.state).toBe("open");
    expect(rejected).toEqual([{ kind: "handoff", id: "c1", code: "unknown_incident" }, { kind: "handoff", id: "c2", code: "unknown_incident" }]);
  });

  it("записи, которые не к месту, не применяются и попадают в rejected с кодом: чужой номер, до открытия, после закрытия", () => {
    const ok = ev({ stage: "model", result: "ok", at: t(20) });
    const { incidents, rejected } = buildIncidents([e, ok], [
      rec({ recordId: "x1", incidentId: "нет|такого|e0", at: t(5), kind: "take" }),
      rec({ recordId: "x2", incidentId: id, at: "2027-01-02T09:00:00Z", kind: "take" }),
      rec({ recordId: "x3", incidentId: id, at: t(25), kind: "take", by: "поздно" }),
      rec({ recordId: "x4", incidentId: id, at: t(6), kind: "resolve", outcome: "fixed", by: "аня" }),
      rec({ recordId: "x5", incidentId: id, at: t(7), kind: "take", by: "после закрытия" }),
    ]);
    expect([...rejected].sort((p, q) => (p.id < q.id ? -1 : 1)).map((r) => [r.id, r.code])).toEqual([
      ["x1", "unknown_incident"],
      ["x2", "before_opening"],
      ["x3", "already_resolved"],
      ["x5", "already_resolved"],
    ]);
    expect(incidents[0]).toMatchObject({ owner: null, resolution: { outcome: "fixed", by: "аня" } });
  });

  it("повторная доставка той же записи или команды — один раз, первая; порядок прихода событий не важен", () => {
    const r1 = rec({ recordId: "r1", incidentId: id, at: t(4), kind: "take", by: "аня" });
    const r1dup = { ...r1, by: "подмена" };
    const c1 = review({ commandId: "c1", at: t(3), by: "первый" });
    const a = buildIncidents([e], [r1, r1dup], [c1, { ...c1, by: "подмена" }]);
    expect(a.incidents[0]).toMatchObject({ owner: { by: "аня" }, handoff: { by: "первый" } });
    const f2 = ev({ stage: "model", result: "failed", at: t(2), reason: "вторая" });
    expect(buildIncidents([f2, e]).incidents[0]).toMatchObject({ reason: e.reason, failedAttempts: 2 });
  });

  it("счётчики сходятся: открыт + на разборе + закрыт = всего; без ответственного считаются только не закрытые", () => {
    const e2 = ev({ stage: "read", result: "failed", at: t(2) });
    const e3 = ev({ stage: "stili", result: "failed", at: t(3) });
    const { incidents } = buildIncidents([e, e2, e3], [
      rec({ recordId: "r1", incidentId: id, at: t(5), kind: "take" }),
      rec({ recordId: "r2", incidentId: buildIncidentId(P1, "read", e2.eventId), at: t(5), kind: "resolve", outcome: "wont_fix", note: "не нужен" }),
    ]);
    expect(incidentCounts(incidents)).toEqual({ total: 3, open: 1, in_review: 1, resolved: 1, unowned: 1 });
  });
});

describe("pipeline-incidents: запись разбора — правила входа", () => {
  const base = { recordId: "r1", incidentId: "a|b|c", at: t(1), by: "аня", kind: "resolve", outcome: "fixed", note: null };
  it("принимает закрытие с результатом и «взял в работу» без результата", () => {
    expect(parseIncidentRecord(base).outcome).toBe("fixed");
    expect(parseIncidentRecord({ ...base, kind: "take", outcome: null }).kind).toBe("take");
  });
  it("закрытие без результата, «взял» с результатом, «не дефект» и «не чиним» без пояснения, пустой автор, лишнее поле «баланс», время без пояса — ошибка", () => {
    expect(() => parseIncidentRecord({ ...base, outcome: null })).toThrow();
    expect(() => parseIncidentRecord({ ...base, kind: "take" })).toThrow();
    expect(() => parseIncidentRecord({ ...base, outcome: "not_an_issue" })).toThrow();
    expect(() => parseIncidentRecord({ ...base, outcome: "wont_fix", note: null })).toThrow();
    expect(parseIncidentRecord({ ...base, outcome: "wont_fix", note: "так задумано" }).note).toBe("так задумано");
    expect(() => parseIncidentRecord({ ...base, by: "  " })).toThrow();
    expect(() => parseIncidentRecord({ ...base, balance: 1 })).toThrow();
    expect(() => parseIncidentRecord({ ...base, at: "2027-01-02 10:00" })).toThrow();
  });
  it("вход не меняется", () => {
    const events = [ev({ stage: "model", result: "failed", at: t(1) })];
    const snap = JSON.stringify(events);
    buildIncidents(events);
    expect(JSON.stringify(events)).toBe(snap);
  });
});
