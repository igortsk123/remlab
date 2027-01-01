import { describe, expect, it } from "vitest";
import { type PipelineEvent } from "@/contracts/catalog-pipeline-event";
import { buildPipelineHistory, currentPipelineProblem } from "@/lib/admin/pipeline-history";

// №1005 (Z4162): история отдельного товара сохраняет повторные попытки и причины. Чистые функции, без базы.
let n = 0;
const ev = (over: Partial<PipelineEvent> & Pick<PipelineEvent, "stage" | "result" | "at">): PipelineEvent => {
  n++;
  return { eventId: `e${String(n).padStart(3, "0")}`, source: "n7", objectId: "p-1", version: 1, attempt: 1, previousStage: null, reason: over.result === "failed" || over.result === "refused" ? "причина" : null, ...over };
};
const t = (min: number) => `2027-01-01T10:${String(min).padStart(2, "0")}:00Z`;

describe("pipeline-history: история товара", () => {
  it("повторные попытки одного этапа остаются все, по порядку; последняя — состояние сейчас; причины каждой неудачи свои", () => {
    const h = buildPipelineHistory("p-1", [
      ev({ stage: "read", result: "failed", attempt: 1, at: t(1), reason: "нет фото" }),
      ev({ stage: "read", result: "failed", attempt: 2, at: t(5), reason: "не открылась страница" }),
      ev({ stage: "read", result: "ok", attempt: 3, at: t(9) }),
    ]);
    const s = h.stages[0]!;
    expect(h.stages).toHaveLength(1);
    expect(s.attempts.map((a) => [a.attempt, a.result])).toEqual([[1, "failed"], [2, "failed"], [3, "ok"]]);
    expect(s.last).toMatchObject({ attempt: 3, result: "ok" });
    expect(s.failures).toBe(2);
    expect(s.reasons.map((r) => r.reason)).toEqual(["нет фото", "не открылась страница"]);
    expect(s.recovered).toBe(true);
  });

  it("одинаковая причина в двух попытках — две строки (не склеивается), этап без ошибок — recovered false", () => {
    const h = buildPipelineHistory("p-1", [
      ev({ stage: "read", result: "failed", attempt: 1, at: t(1), reason: "тот же сбой" }),
      ev({ stage: "read", result: "failed", attempt: 2, at: t(2), reason: "тот же сбой" }),
      ev({ stage: "model", result: "ok", at: t(3) }),
    ]);
    expect(h.stages[0]!.reasons).toHaveLength(2);
    expect(h.stages[0]!.recovered).toBe(false);
    expect(h.stages[1]!.recovered).toBe(false);
    expect(h.stages[1]!.failures).toBe(0);
  });

  it("порядок прихода не важен: события идут по времени, этапы — в порядке первого появления", () => {
    const a = ev({ stage: "read", result: "ok", at: t(1) });
    const b = ev({ stage: "model", result: "failed", at: t(2), reason: "нет меша" });
    const c = ev({ stage: "flat", result: "ok", at: t(3) });
    const h = buildPipelineHistory("p-1", [c, a, b]);
    expect(h.stages.map((s) => s.stage)).toEqual(["read", "model", "flat"]);
    expect(h.current).toBe("flat");
    expect(buildPipelineHistory("p-1", [b, c, a])).toEqual(h);
  });

  it("часовые пояса: событие 12:00+03:00 раньше события 10:00Z (09:00Z против 10:00Z — по-настоящему)", () => {
    const early = ev({ stage: "read", result: "ok", at: "2027-01-01T12:00:00+03:00" });
    const late = ev({ stage: "model", result: "ok", at: "2027-01-01T10:00:00Z" });
    expect(buildPipelineHistory("p-1", [late, early]).stages.map((s) => s.stage)).toEqual(["read", "model"]);
  });

  it("новая версия товара считает попытки с 1 заново: «сейчас» — позднее событие, а не большая попытка", () => {
    const h = buildPipelineHistory("p-1", [
      ev({ stage: "read", result: "failed", version: 1, attempt: 3, at: t(1), reason: "старый сбой" }),
      ev({ stage: "read", result: "ok", version: 2, attempt: 1, at: t(20) }),
    ]);
    expect(h.stages[0]!.last).toMatchObject({ version: 2, attempt: 1, result: "ok" });
    expect(h.stages[0]!.recovered).toBe(true);
    expect(h.stages[0]!.reasons[0]).toMatchObject({ version: 1, attempt: 3, reason: "старый сбой" });
  });

  it("«сейчас» (current) — этап самого позднего события, а не этап с большим номером попытки или версии (круг 2, вердикт p6: H4, H4b)", () => {
    // A: старый этап с попыткой 3 (версия 1) раньше по времени, чем новый этап с попыткой 1 (версия 2) — товар уже на model
    const a = buildPipelineHistory("p-1", [
      ev({ stage: "read", result: "failed", version: 1, attempt: 3, at: t(1), reason: "старый сбой" }),
      ev({ stage: "model", result: "ok", version: 2, attempt: 1, at: t(20) }),
    ]);
    expect(a.current).toBe("model");
    // A2: то же, но события пришли в обратном порядке — ответ тот же
    expect(buildPipelineHistory("p-1", [
      ev({ stage: "model", result: "ok", version: 2, attempt: 1, at: t(20) }),
      ev({ stage: "read", result: "failed", version: 1, attempt: 3, at: t(1), reason: "старый сбой" }),
    ]).current).toBe("model");
    // B: более поздним по времени оказалось событие с МЕНЬШЕЙ версией и большей попыткой (старая версия дописалась позже) — «сейчас» по времени, не по версии
    const b = buildPipelineHistory("p-1", [
      ev({ stage: "read", result: "ok", version: 2, attempt: 1, at: t(1) }),
      ev({ stage: "model", result: "failed", version: 1, attempt: 5, at: t(30), reason: "поздний сбой" }),
    ]);
    expect(b.current).toBe("model");
    // C: позднее событие с меньшей попыткой и меньшей версией, чем у раннего в другом этапе
    const c = buildPipelineHistory("p-1", [
      ev({ stage: "model", result: "ok", version: 3, attempt: 4, at: t(1) }),
      ev({ stage: "flat", result: "ok", version: 1, attempt: 1, at: t(2) }),
    ]);
    expect(c.current).toBe("flat");
  });

  it("попытка и причина сохраняют все поля целиком: источник, время, итог, номера (круг 2, вердикт p6: H17, H18)", () => {
    const h = buildPipelineHistory("p-1", [
      { eventId: "ev-77", source: "n2", objectId: "p-1", stage: "read", previousStage: null, version: 4, attempt: 2, at: "2027-01-01T10:07:00Z", result: "failed", reason: "нет фото" },
    ]);
    expect(h.stages[0]!.attempts).toEqual([
      { eventId: "ev-77", source: "n2", version: 4, attempt: 2, at: "2027-01-01T10:07:00Z", result: "failed", reason: "нет фото" },
    ]);
    expect(h.stages[0]!.last).toEqual(h.stages[0]!.attempts[0]);
    expect(h.stages[0]!.reasons).toEqual([
      { version: 4, attempt: 2, at: "2027-01-01T10:07:00Z", result: "failed", reason: "нет фото" },
    ]);
  });

  it("повторная доставка того же события — один раз, и остаётся первая; число отброшенных видно", () => {
    const first = ev({ stage: "read", result: "failed", at: t(1), reason: "первая причина" });
    const again = { ...first, reason: "другая причина при повторе", at: t(30) };
    const h = buildPipelineHistory("p-1", [first, again, { ...first }]);
    expect(h.events).toBe(1);
    expect(h.duplicates).toBe(2);
    expect(h.stages[0]!.attempts).toHaveLength(1);
    expect(h.stages[0]!.reasons[0]!.reason).toBe("первая причина");
  });

  it("то же eventId у другого источника или другого товара — не повтор", () => {
    const a = ev({ stage: "read", result: "ok", at: t(1), eventId: "same", source: "n2" });
    const b = ev({ stage: "model", result: "ok", at: t(2), eventId: "same", source: "n5" });
    const h = buildPipelineHistory("p-1", [a, b]);
    expect(h.events).toBe(2);
    expect(h.duplicates).toBe(0);
  });

  it("чужие товары в историю не попадают", () => {
    const h = buildPipelineHistory("p-1", [ev({ stage: "read", result: "ok", at: t(1) }), ev({ stage: "read", result: "failed", at: t(2), objectId: "p-2" })]);
    expect(h.events).toBe(1);
    expect(h.stages[0]!.failures).toBe(0);
  });

  it("событий нет — пустая история, «сейчас» нет, проблемы нет", () => {
    const h = buildPipelineHistory("p-1", []);
    expect(h).toEqual({ objectId: "p-1", stages: [], current: null, events: 0, duplicates: 0 });
    expect(currentPipelineProblem(h)).toBeNull();
  });

  it("отказ правила и «пропущено» считаются по-разному: отказ — неудача с причиной, пропуск — нет", () => {
    const h = buildPipelineHistory("p-1", [
      ev({ stage: "read", result: "skipped", at: t(1) }),
      ev({ stage: "model", result: "refused", at: t(2), reason: "размер не сходится" }),
    ]);
    expect(h.stages[0]!.failures).toBe(0);
    expect(h.stages[1]!.failures).toBe(1);
    expect(h.stages[1]!.reasons[0]).toMatchObject({ result: "refused", reason: "размер не сходится" });
  });

  it("что держит товар сейчас: самый поздний этап, где последняя попытка не удалась; починили — проблемы нет", () => {
    const stuck = buildPipelineHistory("p-1", [
      ev({ stage: "read", result: "failed", at: t(1), reason: "не прочиталось" }),
      ev({ stage: "model", result: "failed", attempt: 1, at: t(2), reason: "нет меша" }),
      ev({ stage: "model", result: "failed", attempt: 2, at: t(3), reason: "снова нет меша" }),
    ]);
    expect(currentPipelineProblem(stuck)).toEqual({ stage: "model", result: "failed", reason: "снова нет меша", attempt: 2 });
    const fixed = buildPipelineHistory("p-1", [
      ev({ stage: "model", result: "failed", attempt: 1, at: t(2), reason: "нет меша" }),
      ev({ stage: "model", result: "ok", attempt: 2, at: t(3) }),
    ]);
    expect(currentPipelineProblem(fixed)).toBeNull();
  });

  it("история не меняет входной список событий", () => {
    const input = [ev({ stage: "model", result: "ok", at: t(5) }), ev({ stage: "read", result: "ok", at: t(1) })];
    const copy = structuredClone(input);
    buildPipelineHistory("p-1", input);
    expect(input).toEqual(copy);
  });
});
