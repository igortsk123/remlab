import { describe, expect, it } from "vitest";
import { trialStage } from "@/contracts/trial";
import {
  PLAN_STAGE_IDS,
  PLAN_STAGE_LABEL,
  PLAN_STAGES_SKIPPABLE,
  TRIAL_STAGE_PLAN,
  canPlanAdvance,
  isPlanFinal,
  planNextStages,
  planStageId,
  planStageIndex,
  type PlanStageId,
} from "@/contracts/plan-pipeline";

// Z4080 (план Астры №1011, тип А): общий порядок этапов задания — от приёма до готового тура и фотографий.
// Эталоны ниже записаны руками, не вычисляются кодом: тест сверяет код с задуманным порядком, а не код с самим собой.
const ORDER = ["accepted", "queued", "reading", "furnishing", "tour", "photos", "ready"] as const;
const NEXT: Record<string, string[]> = {
  accepted: ["queued"],
  queued: ["reading"],
  reading: ["furnishing", "tour"],
  furnishing: ["tour"],
  tour: ["photos", "ready"],
  photos: ["ready"],
  ready: [],
};

describe("Z4080 plan-pipeline: порядок этапов", () => {
  it("этапы идут ровно в записанном порядке, без повторов; номер этапа — его место", () => {
    expect([...PLAN_STAGE_IDS]).toEqual([...ORDER]);
    expect(new Set(PLAN_STAGE_IDS).size).toBe(7);
    ORDER.forEach((id, i) => expect(planStageIndex(id)).toBe(i));
  });

  it("у каждого этапа есть слова для человека, без служебных слов и без англицизмов-обрывков", () => {
    expect(PLAN_STAGE_LABEL).toEqual({
      accepted: "Принято",
      queued: "Ждёт очереди",
      reading: "Читаем планировку",
      furnishing: "Подбираем и расставляем мебель",
      tour: "Собираем 3D-тур",
      photos: "Готовим фотографии комнат",
      ready: "Готово",
    });
    expect(Object.keys(PLAN_STAGE_LABEL)).toEqual([...ORDER]);
  });

  it("необязательных этапов два — мебель и фотографии; остальные обязательны", () => {
    expect([...PLAN_STAGES_SKIPPABLE]).toEqual(["furnishing", "photos"]);
  });

  it("только «Готово» — последний этап", () => {
    for (const id of ORDER) expect(isPlanFinal(id), id).toBe(id === "ready");
  });

  it("словарь этапов для разбора входа: свои слова проходят, чужие и пустое — нет", () => {
    for (const id of ORDER) expect(planStageId.parse(id)).toBe(id);
    for (const bad of ["", "done", "Ready", "failed", "furniture", 3, null]) expect(planStageId.safeParse(bad).success, String(bad)).toBe(false);
  });
});

describe("Z4080 plan-pipeline: переходы", () => {
  it("от каждого этапа — ровно те следующие, что записаны (необязательный можно перескочить, обязательный нельзя)", () => {
    for (const id of ORDER) expect(planNextStages(id), id).toEqual(NEXT[id]);
  });

  it("canPlanAdvance по всем 49 парам совпадает с записанной таблицей: вперёд по порядку, назад, на себя и через обязательный — нельзя", () => {
    let yes = 0;
    for (const a of ORDER) {
      for (const b of ORDER) {
        const want = NEXT[a]!.includes(b);
        expect(canPlanAdvance(a, b), `${a}→${b}`).toBe(want);
        if (want) yes++;
      }
    }
    expect(yes).toBe(8);      // 1+1+2+1+2+1+0
  });

  it("отдельные случаи словами: без мебели сразу в тур; без фотографий сразу в «Готово»; из очереди в тур нельзя; назад нельзя", () => {
    expect(canPlanAdvance("reading", "tour")).toBe(true);
    expect(canPlanAdvance("tour", "ready")).toBe(true);
    expect(canPlanAdvance("queued", "tour")).toBe(false);
    expect(canPlanAdvance("accepted", "reading")).toBe(false);
    expect(canPlanAdvance("photos", "tour")).toBe(false);
    expect(canPlanAdvance("reading", "reading")).toBe(false);
    expect(canPlanAdvance("ready", "accepted")).toBe(false);
  });

  it("результат — новый список: правка его не портит следующий вызов", () => {
    const a = planNextStages("reading");
    a.push("ready" as PlanStageId);
    expect(planNextStages("reading")).toEqual(["furnishing", "tour"]);
  });
});

describe("Z4080 plan-pipeline: связь с этапами чтения планировки (trialStage)", () => {
  it("соответствие записано руками для всех 9 этапов чтения; второй проход и сохранение — это всё ещё чтение; «done» чтения — не «Готово» задания", () => {
    expect(TRIAL_STAGE_PLAN).toEqual({
      queued: "queued",
      raster: "reading",
      labels: "reading",
      walls: "reading",
      repair: "reading",
      verify: "reading",
      redraw: "reading",
      export: "reading",
      done: null,
    });
  });

  it("ни один этап чтения не потерян и не лишний: ключи равны списку trialStage из контракта пробы", () => {
    expect(Object.keys(TRIAL_STAGE_PLAN).sort()).toEqual([...trialStage.options].sort());
  });

  it("всё, во что превращаются этапы чтения, — настоящие общие этапы, и это только «очередь» и «чтение» (мебель, тур и фото чтение не определяет)", () => {
    const got = new Set(Object.values(TRIAL_STAGE_PLAN).filter((x): x is PlanStageId => x !== null));
    expect([...got].sort()).toEqual(["queued", "reading"]);
    for (const x of got) expect(planStageId.safeParse(x).success).toBe(true);
  });
});
