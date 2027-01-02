import { describe, expect, it } from "vitest";
import type { PipelineEvent } from "@/contracts/catalog-pipeline-event";
import {
  buildIncidentId,
  buildIncidents,
  type IncidentRecord,
  type ReviewHandoff,
} from "@/lib/admin/pipeline-incidents";

// Z4450 (доделка к Z4164, инциденты конвейера, №1009): ветки, которых тест Z4164 не видит, — границы полосы по времени, передача не той командой, выбор
// первой передачи, порядок записей по времени при обратных номерах. Чистые функции, без базы. Файл Z4164 не менялся, код lib не менялся.
//  G5  запись человека ПОСЛЕ того, как этап сам выполнился (закрытие без человека) — already_resolved, а до выполнения принимается;
//  G9  передача на разбор за границами полосы (после выполненного шага, до первой неудачи) к закрытому инциденту не липнет;
//  G15 команда не review (stop, retry, continue) — rejected с кодом not_review, к инциденту не применяется;
//  G16 две передачи с разными номерами — берётся первая, а не последняя;
//  G17 записи разбора идут по времени, а не по номеру (номера в обратном порядке), при равном времени — по номеру;
//  (в) замечание c5: две полосы подряд у одного этапа «впритык» по времени — какая полоса получает передачу на разбор (текущее поведение записано, решает ведущий).
let n = 0;
const P1 = "7_abc";
const t = (min: number) => `2027-01-02T10:${String(min).padStart(2, "0")}:00Z`;
const ev = (over: Partial<PipelineEvent> & Pick<PipelineEvent, "stage" | "result" | "at">): PipelineEvent => {
  n++;
  const bad = over.result === "failed" || over.result === "refused";
  return { eventId: `x${String(n).padStart(3, "0")}`, source: "n7", objectId: P1, version: 1, attempt: 1, previousStage: null, reason: bad ? "photo_not_cut" : null, ...over };
};
const rec = (over: Partial<IncidentRecord> & Pick<IncidentRecord, "recordId" | "incidentId" | "at" | "kind">): IncidentRecord => ({ by: "аня", outcome: null, note: null, ...over });
const review = (over: Partial<ReviewHandoff> & Pick<ReviewHandoff, "commandId" | "at">): ReviewHandoff => ({ objectId: P1, stage: "model", command: "review", reason: "на разбор", by: "владелец", ...over });

describe("pipeline-incidents (Z4450): запись человека и время выполненного шага (G5)", () => {
  const failed = ev({ stage: "model", result: "failed", at: t(1) });
  const okay = ev({ stage: "model", result: "ok", at: t(20) });
  const id = buildIncidentId(P1, "model", failed.eventId);

  it("до выполненного шага запись принимается: ответственный назначен, инцидент всё равно закрыт самим этапом (recovered)", () => {
    const { incidents, rejected } = buildIncidents([failed, okay], [rec({ recordId: "r1", incidentId: id, at: t(19), kind: "take", by: "до" })]);
    expect(rejected).toEqual([]);
    expect(incidents[0]).toMatchObject({ owner: { by: "до", at: t(19) }, state: "resolved", resolution: { outcome: "recovered", at: t(20), by: null } });
  });

  it("в тот же миг, когда этап выполнился, запись ещё принимается (текущее поведение: строго после — отказ)", () => {
    const { incidents, rejected } = buildIncidents([failed, okay], [rec({ recordId: "r1", incidentId: id, at: t(20), kind: "take", by: "вмиг" })]);
    expect(rejected).toEqual([]);
    expect(incidents[0]!.owner).toEqual({ by: "вмиг", at: t(20) });
  });

  it("после выполненного шага «взял» и «закрыл» не применяются: already_resolved, ответственного нет, итог остаётся recovered", () => {
    const late = buildIncidents([failed, okay], [rec({ recordId: "r1", incidentId: id, at: t(21), kind: "take", by: "поздно" })]);
    expect(late.rejected).toEqual([{ kind: "record", id: "r1", code: "already_resolved" }]);
    expect(late.incidents[0]).toMatchObject({ owner: null, state: "resolved", resolution: { outcome: "recovered", by: null, note: null } });
    const close = buildIncidents([failed, okay], [rec({ recordId: "r2", incidentId: id, at: t(25), kind: "resolve", outcome: "fixed", by: "аня" })]);
    expect(close.rejected).toEqual([{ kind: "record", id: "r2", code: "already_resolved" }]);
    expect(close.incidents[0]!.resolution).toMatchObject({ outcome: "recovered", by: null });
  });

  it("этап не выполнялся — запись в любой поздний час принимается (граница есть только у закрытой самим этапом полосы)", () => {
    const { incidents, rejected } = buildIncidents([failed], [rec({ recordId: "r1", incidentId: id, at: t(59), kind: "take", by: "ночью" })]);
    expect(rejected).toEqual([]);
    expect(incidents[0]).toMatchObject({ state: "in_review", owner: { by: "ночью" } });
  });
});

describe("pipeline-incidents (Z4450): передача на разбор и границы полосы (G9)", () => {
  // две полосы одного этапа: неудача 1, выполнено 10, снова неудача 20
  const a = ev({ stage: "model", result: "failed", at: t(1) });
  const ok = ev({ stage: "model", result: "ok", at: t(10) });
  const b = ev({ stage: "model", result: "failed", at: t(20), reason: "снова" });
  const idA = buildIncidentId(P1, "model", a.eventId);
  const idB = buildIncidentId(P1, "model", b.eventId);

  it("передача между полосами (после выполненного шага, до новой неудачи) не липнет ни к первому инциденту, ни ко второму — в rejected", () => {
    const { incidents, rejected } = buildIncidents([a, ok, b], [], [review({ commandId: "c1", at: t(15) })]);
    expect(rejected).toEqual([{ kind: "handoff", id: "c1", code: "unknown_incident" }]);
    expect(incidents.map((i) => [i.incidentId, i.handoff, i.state])).toEqual([[idA, null, "resolved"], [idB, null, "open"]]);
  });

  it("передача после новой неудачи уходит во ВТОРОЙ инцидент, закрытый первый её не получает", () => {
    const { incidents, rejected } = buildIncidents([a, ok, b], [], [review({ commandId: "c2", at: t(25), reason: "второй раз" })]);
    expect(rejected).toEqual([]);
    expect(incidents[0]).toMatchObject({ incidentId: idA, handoff: null, state: "resolved" });
    expect(incidents[1]).toMatchObject({ incidentId: idB, state: "in_review", handoff: { commandId: "c2", reason: "второй раз" } });
  });

  it("передача внутри первой полосы — в первый, а до самой первой неудачи — никуда", () => {
    const inside = buildIncidents([a, ok, b], [], [review({ commandId: "c3", at: t(5) })]);
    expect(inside.rejected).toEqual([]);
    expect(inside.incidents[0]).toMatchObject({ incidentId: idA, handoff: { commandId: "c3" } });
    expect(inside.incidents[1]!.handoff).toBeNull();
    const before = buildIncidents([a, ok, b], [], [review({ commandId: "c4", at: "2027-01-02T09:59:00Z" })]);
    expect(before.rejected).toEqual([{ kind: "handoff", id: "c4", code: "unknown_incident" }]);
    expect(before.incidents.every((i) => i.handoff === null)).toBe(true);
  });

  it("границы включены (текущее поведение): в миг первой неудачи и в миг выполненного шага передача ещё принимается", () => {
    const atOpen = buildIncidents([a, ok, b], [], [review({ commandId: "c5", at: t(1) })]);
    expect(atOpen.rejected).toEqual([]);
    expect(atOpen.incidents[0]!.handoff).toMatchObject({ commandId: "c5" });
    const atEnd = buildIncidents([a, ok, b], [], [review({ commandId: "c6", at: t(10) })]);
    expect(atEnd.rejected).toEqual([]);
    expect(atEnd.incidents[0]!.handoff).toMatchObject({ commandId: "c6" });
  });
});

describe("pipeline-incidents (Z4450): команда не review (G15)", () => {
  const failed = ev({ stage: "model", result: "failed", at: t(1) });

  it("stop, retry и continue — rejected с кодом not_review, к инциденту не применяются (он остаётся открытым)", () => {
    const { incidents, rejected } = buildIncidents([failed], [], [
      review({ commandId: "s1", at: t(3), command: "stop" }),
      review({ commandId: "s2", at: t(4), command: "retry", reason: null }),
      review({ commandId: "s3", at: t(5), command: "continue", reason: null }),
    ]);
    expect(rejected).toEqual([
      { kind: "handoff", id: "s1", code: "not_review" },
      { kind: "handoff", id: "s2", code: "not_review" },
      { kind: "handoff", id: "s3", code: "not_review" },
    ]);
    expect(incidents[0]).toMatchObject({ state: "open", handoff: null, owner: null });
  });

  it("код not_review ставится раньше поиска инцидента: stop чужого этапа — тоже not_review, а не unknown_incident; повтор той же команды — одна запись", () => {
    const { rejected } = buildIncidents([failed], [], [
      review({ commandId: "s1", at: t(3), command: "stop", stage: "stili" }),
      review({ commandId: "s1", at: t(3), command: "stop", stage: "stili" }),
    ]);
    expect(rejected).toEqual([{ kind: "handoff", id: "s1", code: "not_review" }]);
  });

  it("настоящая review рядом с чужими командами принимается, а не «липнет» по ошибке к первой", () => {
    const { incidents, rejected } = buildIncidents([failed], [], [review({ commandId: "s1", at: t(3), command: "stop" }), review({ commandId: "c1", at: t(4) })]);
    expect(rejected).toEqual([{ kind: "handoff", id: "s1", code: "not_review" }]);
    expect(incidents[0]!.handoff).toMatchObject({ commandId: "c1" });
  });
});

describe("pipeline-incidents (Z4450): две передачи на разбор (G16)", () => {
  const failed = ev({ stage: "model", result: "failed", at: t(1) });

  it("две передачи с разными номерами: инциденту достаётся первая, а не последняя", () => {
    const { incidents } = buildIncidents([failed], [], [
      review({ commandId: "c1", at: t(3), by: "первый", reason: "первая причина" }),
      review({ commandId: "c2", at: t(4), by: "второй", reason: "вторая причина" }),
    ]);
    expect(incidents[0]!.handoff).toEqual({ commandId: "c1", by: "первый", at: t(3), reason: "первая причина" });
  });

  it("(решение ведущему) вторая передача к тому же инциденту молча не применяется и в rejected её нет — записано как есть", () => {
    const { rejected } = buildIncidents([failed], [], [review({ commandId: "c1", at: t(3) }), review({ commandId: "c2", at: t(4) })]);
    expect(rejected).toEqual([]);
  });

  it("у передачи без причины в инциденте стоит «причина не указана», а не пусто", () => {
    const { incidents } = buildIncidents([failed], [], [review({ commandId: "c1", at: t(3), reason: null })]);
    expect(incidents[0]!.handoff).toMatchObject({ commandId: "c1", reason: "причина не указана" });
  });
});

describe("pipeline-incidents (Z4450): порядок записей разбора (G17)", () => {
  const failed = ev({ stage: "model", result: "failed", at: t(1) });
  const id = buildIncidentId(P1, "model", failed.eventId);

  it("номера записей в обратном порядке: ответственный — тот, кто взял позже по времени, а не с большим номером", () => {
    const { incidents } = buildIncidents([failed], [
      rec({ recordId: "r9", incidentId: id, at: t(4), kind: "take", by: "раньше" }),
      rec({ recordId: "r1", incidentId: id, at: t(8), kind: "take", by: "позже" }),
    ]);
    expect(incidents[0]!.owner).toEqual({ by: "позже", at: t(8) });
  });

  it("то же при прямом порядке прихода и при обратном — результат один", () => {
    const x = rec({ recordId: "r9", incidentId: id, at: t(4), kind: "take", by: "раньше" });
    const y = rec({ recordId: "r1", incidentId: id, at: t(8), kind: "take", by: "позже" });
    expect(buildIncidents([failed], [x, y]).incidents[0]!.owner).toEqual(buildIncidents([failed], [y, x]).incidents[0]!.owner);
  });

  it("одно время у двух записей — по номеру записи: последним применяется большой номер", () => {
    const { incidents } = buildIncidents([failed], [
      rec({ recordId: "r2", incidentId: id, at: t(5), kind: "take", by: "второй" }),
      rec({ recordId: "r1", incidentId: id, at: t(5), kind: "take", by: "первый" }),
    ]);
    expect(incidents[0]!.owner).toEqual({ by: "второй", at: t(5) });
  });

  it("закрытие с меньшим номером, но раньше по времени, побеждает: запись «взял» позже уже отклонена, а не перебивает закрытие", () => {
    const { incidents, rejected } = buildIncidents([failed], [
      rec({ recordId: "r9", incidentId: id, at: t(3), kind: "resolve", outcome: "fixed", by: "аня" }),
      rec({ recordId: "r1", incidentId: id, at: t(6), kind: "take", by: "боря" }),
    ]);
    expect(incidents[0]).toMatchObject({ owner: null, resolution: { outcome: "fixed", by: "аня", at: t(3) } });
    expect(rejected).toEqual([{ kind: "record", id: "r1", code: "already_resolved" }]);
  });
});

describe("pipeline-incidents (Z4450): две полосы впритык по времени (замечание c5, в)", () => {
  // неудача 1, выполнено 5, в ту же минуту новая неудача (порядок внутри минуты — по версии, попытке и номеру события)
  const a = ev({ stage: "model", result: "failed", at: t(1) });
  const ok = ev({ stage: "model", result: "ok", at: t(5) });
  const b = ev({ stage: "model", result: "failed", at: t(5), reason: "снова" });
  const idA = buildIncidentId(P1, "model", a.eventId);
  const idB = buildIncidentId(P1, "model", b.eventId);

  it("события в ту же минуту дают ДВЕ полосы: первая закрыта выполненным шагом, вторая открыта", () => {
    const { incidents } = buildIncidents([a, ok, b]);
    expect(incidents.map((i) => [i.incidentId, i.state])).toEqual([[idA, "resolved"], [idB, "open"]]);
  });

  it("(решение ведущему) передача ровно в эту минуту уходит в ПЕРВУЮ полосу — она уже закрыта, вторая остаётся открытой без передачи", () => {
    const { incidents, rejected } = buildIncidents([a, ok, b], [], [review({ commandId: "c1", at: t(5) })]);
    expect(rejected).toEqual([]);
    expect(incidents[0]).toMatchObject({ incidentId: idA, state: "resolved", handoff: { commandId: "c1" } });
    expect(incidents[1]).toMatchObject({ incidentId: idB, state: "open", handoff: null });
  });

  it("записи с явным номером инцидента в эту минуту принимаются обе: и в закрытую первую (граница включена), и во вторую", () => {
    const { incidents, rejected } = buildIncidents([a, ok, b], [
      rec({ recordId: "r1", incidentId: idA, at: t(5), kind: "take", by: "первой" }),
      rec({ recordId: "r2", incidentId: idB, at: t(5), kind: "take", by: "второй" }),
    ]);
    expect(rejected).toEqual([]);
    expect(incidents[0]!.owner).toEqual({ by: "первой", at: t(5) });
    expect(incidents[1]).toMatchObject({ state: "in_review", owner: { by: "второй", at: t(5) } });
  });
});
