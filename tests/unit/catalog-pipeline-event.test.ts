import { describe, expect, it } from "vitest";
import { ZodError } from "zod";

import {
  PIPELINE_EVENT_RESULTS,
  PIPELINE_EVENT_SOURCES,
  parsePipelineEvent,
  pipelineEventKey,
  pipelineEventMs,
  type PipelineEvent,
} from "@/contracts/catalog-pipeline-event";

// Z4159 (№1002): событие конвейера. Условные данные: номера и этапы выдуманы для проверки формы, настоящих людей и магазинов нет.
const OK: Record<string, unknown> = {
  eventId: "ev-0001",
  source: "n2",
  objectId: "item-77",
  version: 2,
  attempt: 1,
  at: "2027-01-01T14:32:10Z",
  stage: "model_ready",
  previousStage: "source_chosen",
  result: "ok",
  reason: null,
};

const bad = (patch: Record<string, unknown>): Record<string, unknown> => ({ ...OK, ...patch });
const fails = (input: unknown, path?: string): void => {
  try {
    parsePipelineEvent(input);
  } catch (e) {
    expect(e).toBeInstanceOf(ZodError);
    if (path) expect((e as ZodError).issues.map((i) => i.path.join("."))).toContain(path);
    return;
  }
  throw new Error(`событие принято, а должно быть отвергнуто: ${JSON.stringify(input)}`);
};

describe("событие конвейера (№1002)", () => {
  it("верное событие принимается как есть: время, попытка, результат и предыдущий этап на месте", () => {
    const e: PipelineEvent = parsePipelineEvent(OK);
    expect(e).toEqual(OK);
    expect(e.attempt).toBe(1);
    expect(e.previousStage).toBe("source_chosen");
    expect(e.result).toBe("ok");
    expect(e.at).toBe("2027-01-01T14:32:10Z");
  });

  it("каждое обязательное поле нужно: без него — отказ, и отказ называет это поле", () => {
    for (const k of Object.keys(OK)) {
      const rest = { ...OK };
      delete rest[k];
      fails(rest, k);
    }
  });

  it("попытка и версия — целые с 1: 0, дробь, отрицательное, строка не проходят", () => {
    for (const v of [0, 1.5, -1, "1", null]) {
      fails(bad({ attempt: v }), "attempt");
      fails(bad({ version: v }), "version");
    }
    expect(parsePipelineEvent(bad({ attempt: 7, version: 3 })).attempt).toBe(7);
  });

  it("время — ISO с часовым поясом и существующее: без пояса, просто дата, 31 февраля, число не проходят", () => {
    for (const t of ["2027-01-01T14:32:10", "2027-01-01", "2027-02-31T10:00:00Z", "вчера", 1735741930000, ""]) fails(bad({ at: t }), "at");
    expect(parsePipelineEvent(bad({ at: "2027-01-01T14:32:10+03:00" })).at).toBe("2027-01-01T14:32:10+03:00");
    expect(parsePipelineEvent(bad({ at: "2027-01-01T14:32:10.250Z" })).at).toBe("2027-01-01T14:32:10.250Z");
  });

  it("результат — один из четырёх слов; «не выполнено» и «отказано» без причины не проходят, у «выполнено» причины нет", () => {
    expect(PIPELINE_EVENT_RESULTS).toEqual(["ok", "failed", "skipped", "refused"]);
    fails(bad({ result: "done" }), "result");
    fails(bad({ result: "failed", reason: null }), "reason");
    fails(bad({ result: "refused", reason: null }), "reason");
    fails(bad({ result: "failed", reason: "   " }), "reason");
    fails(bad({ result: "ok", reason: "лишняя причина" }), "reason");
    expect(parsePipelineEvent(bad({ result: "failed", reason: "нет исходника" })).reason).toBe("нет исходника");
    expect(parsePipelineEvent(bad({ result: "skipped", reason: null })).result).toBe("skipped");
    expect(parsePipelineEvent(bad({ result: "skipped", reason: "шаг не нужен" })).reason).toBe("шаг не нужен");
  });

  it("предыдущий этап: первый этап объекта — null; равный самому этапу — ошибка; имя этапа — латиница с буквы", () => {
    expect(parsePipelineEvent(bad({ previousStage: null })).previousStage).toBeNull();
    fails(bad({ previousStage: "model_ready" }), "previousStage");
    for (const s of ["", "Model", "1abc", "a", "модель", "a b", "x".repeat(41)]) {
      fails(bad({ stage: s }), "stage");
      fails(bad({ previousStage: s }), "previousStage");
    }
  });

  it("источник — только n2, n5, n7, cabinet", () => {
    expect([...PIPELINE_EVENT_SOURCES]).toEqual(["n2", "n5", "n7", "cabinet"]);
    for (const s of PIPELINE_EVENT_SOURCES) expect(parsePipelineEvent(bad({ source: s })).source).toBe(s);
    fails(bad({ source: "n3" }), "source");
  });

  it("деньги в событие не входят (TG 2000): поля про мебель, 3D, баланс, списание — ошибка, а не молча принятое", () => {
    for (const extra of [{ charged: 1 }, { furniture: true }, { balance: 9 }, { model3d: "ready" }, { replacement: "x" }]) fails({ ...OK, ...extra });
  });

  it("воспроизводимо: тот же вход — тот же разбор; вход не меняется; ответ не делит объект с входом", () => {
    const input = { ...OK };
    const before = JSON.stringify(input);
    const a = parsePipelineEvent(input);
    expect(a).toEqual(parsePipelineEvent(input));
    expect(JSON.stringify(input)).toBe(before);
    expect(a).not.toBe(input);
    a.attempt = 99;
    expect(parsePipelineEvent(input).attempt).toBe(1);
  });

  it("ключ повторной доставки: источник + объект + номер события; другой источник, объект или номер — другой ключ", () => {
    const e = parsePipelineEvent(OK);
    expect(pipelineEventKey(e)).toBe("n2|item-77|ev-0001");
    expect(pipelineEventKey({ ...e, source: "n5" })).not.toBe(pipelineEventKey(e));
    expect(pipelineEventKey({ ...e, objectId: "item-78" })).not.toBe(pipelineEventKey(e));
    expect(pipelineEventKey({ ...e, eventId: "ev-0002" })).not.toBe(pipelineEventKey(e));
    // версия и попытка в ключ НЕ входят: повтор доставки того же события не должен стать «новым»
    const again: PipelineEvent = { ...e, attempt: 2, version: 5 };
    expect(pipelineEventKey(again)).toBe(pipelineEventKey(e));
  });

  it("время для порядка: разные пояса — одно время; позже — больше", () => {
    const a = parsePipelineEvent(bad({ at: "2027-01-01T14:00:00Z" }));
    const b = parsePipelineEvent(bad({ at: "2027-01-01T17:00:00+03:00" }));
    const c = parsePipelineEvent(bad({ at: "2027-01-01T14:00:01Z" }));
    expect(pipelineEventMs(a)).toBe(pipelineEventMs(b));
    expect(pipelineEventMs(c)).toBeGreaterThan(pipelineEventMs(a));
  });

  it("на экран и в журнал нечего утекать: в верном событии нет адресов, @, телефонов, ключей", () => {
    expect(JSON.stringify(parsePipelineEvent(OK))).not.toMatch(/https?:|@|\+\d|\d{6,}|token|secret/i);
  });
});
