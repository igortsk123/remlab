import { describe, expect, it } from "vitest";
import type { TrialStage, TrialStatus } from "@/contracts/trial";
import { PLAN_DELAY_MINUTES, PLANNING_DONE_TEXT, planProgress, planStageOf, type PlanProgressInput } from "@/lib/lk/plan-progress";

// Все ожидаемые слова и числа записаны руками (план Астры №1016 и поправка владельца TG 2000), а не вычислены тем же кодом.
const T0 = "2027-01-01T10:00:00Z";
const at = (min: number): Date => new Date(Date.parse(T0) + min * 60_000);
const iso = (min: number): string => at(min).toISOString();

const base = (over: Partial<PlanProgressInput> = {}): PlanProgressInput => ({
  status: "running",
  stage: "raster",
  stages: [{ stage: "queued", at: iso(0) }, { stage: "raster", at: iso(1) }],
  createdAt: T0,
  furniture: "pending",
  tourPublished: false,
  photos: "pending",
  ...over,
});
/** Чтение закончено: статус done, этап done. */
const readDone = (over: Partial<PlanProgressInput> = {}): PlanProgressInput => base({ status: "done", stage: "done", stages: [{ stage: "queued", at: iso(0) }, { stage: "done", at: iso(10) }], ...over });

describe("planStageOf — общий этап по полям задания", () => {
  it("задание только принято: журнала этапов нет → «accepted»", () => {
    expect(planStageOf(base({ status: "queued", stage: "queued", stages: [] }))).toBe("accepted");
  });
  it("задание в очереди, журнал уже есть → «queued»; то же для running/queued", () => {
    expect(planStageOf(base({ status: "queued", stage: "queued", stages: [{ stage: "queued", at: iso(0) }] }))).toBe("queued");
    expect(planStageOf(base({ status: "running", stage: "queued" }))).toBe("queued");
  });
  it("каждый этап чтения (кроме queued/done) — «reading», пока задание идёт", () => {
    const stages: TrialStage[] = ["raster", "labels", "walls", "repair", "verify", "redraw", "export"];
    for (const s of stages) expect(planStageOf(base({ stage: s })), s).toBe("reading");
  });
  it("чтение закончено: мебель ждёт → «furnishing»", () => {
    expect(planStageOf(readDone({ furniture: "pending" }))).toBe("furnishing");
  });
  it("статус done важнее этапа: статус done при этапе export — чтение закончено", () => {
    expect(planStageOf(base({ status: "done", stage: "export", furniture: "pending" }))).toBe("furnishing");
  });
  it("мебели нет или она сделана, тур не опубликован → «tour»", () => {
    expect(planStageOf(readDone({ furniture: "none" }))).toBe("tour");
    expect(planStageOf(readDone({ furniture: "done" }))).toBe("tour");
  });
  it("тур опубликован, фотографии ждут → «photos»", () => {
    expect(planStageOf(readDone({ furniture: "done", tourPublished: true, photos: "pending" }))).toBe("photos");
  });
  it("тур опубликован, фотографий нет или готовы → «ready»", () => {
    expect(planStageOf(readDone({ furniture: "done", tourPublished: true, photos: "none" }))).toBe("ready");
    expect(planStageOf(readDone({ furniture: "done", tourPublished: true, photos: "done" }))).toBe("ready");
  });
  it("мебель ещё ждёт — тур не обгоняет её, даже если опубликован", () => {
    expect(planStageOf(readDone({ furniture: "pending", tourPublished: true, photos: "done" }))).toBe("furnishing");
  });
  it("плохой этап или статус — ошибка разбора, а не молчаливое «принято»", () => {
    expect(() => planStageOf(base({ stage: "bogus" as unknown as TrialStage }))).toThrow();
    expect(() => planStageOf(base({ status: "bogus" as unknown as TrialStatus }))).toThrow();
  });
});

describe("planProgress — слова, ожидание, задержка", () => {
  it("принято: «Принято», ожидает, ожидание — от создания", () => {
    const p = planProgress(base({ status: "queued", stage: "queued", stages: [] }), at(3));
    expect(p.stage).toBe("accepted");
    expect(p.label).toBe("Принято");
    expect(p.text).toBe("Принято");
    expect(p.outcome).toBe("waiting");
    expect(p.planningDone).toBe(false);
    expect(p.waitMinutes).toBe(3);
    expect(p.delayed).toBe(false);
  });
  it("в очереди: «Ждёт очереди», исход — ожидает (как и у «принято»), а не «идёт»", () => {
    const a = planProgress(base({ status: "queued", stage: "queued", stages: [{ stage: "queued", at: iso(0) }] }), at(3));
    expect(a.stage).toBe("queued");
    expect(a.text).toBe("Ждёт очереди");
    expect(a.outcome).toBe("waiting");
    expect(a.planningDone).toBe(false);
    expect(planProgress(base({ status: "running", stage: "queued" }), at(3)).outcome).toBe("waiting");
  });
  it("порог задержки: на границе (5 мин у «принято») ещё не задержка, минутой позже — задержка", () => {
    const i = base({ status: "queued", stage: "queued", stages: [] });
    expect(planProgress(i, at(5)).delayed).toBe(false);
    expect(planProgress(i, at(6)).delayed).toBe(true);
    expect(planProgress(i, at(6)).waitMinutes).toBe(6);
  });
  it("пороги задержки по этапам — записаны руками", () => {
    expect(PLAN_DELAY_MINUTES).toEqual({ accepted: 5, queued: 15, reading: 10, furnishing: 20, tour: 15, photos: 15 });
  });
  it("ожидание считается от последней записи журнала, даже если журнал не по порядку", () => {
    const i = base({ stages: [{ stage: "raster", at: iso(20) }, { stage: "queued", at: iso(0) }] });
    const p = planProgress(i, at(30));
    expect(p.waitMinutes).toBe(10);
    expect(p.delayed).toBe(false);
    expect(planProgress(i, at(31)).delayed).toBe(true);
  });
  it("ожидание — целые минуты вниз: 5 мин 59 сек = 5", () => {
    const i = base({ status: "queued", stage: "queued", stages: [] });
    expect(planProgress(i, new Date(Date.parse(T0) + 359_000)).waitMinutes).toBe(5);
  });
  it("часы раньше записи (сдвиг) не дают отрицательное ожидание", () => {
    expect(planProgress(base(), at(-5)).waitMinutes).toBe(0);
  });
  it("чтение идёт: «Читаем планировку», идёт, планировка ещё не готова", () => {
    const p = planProgress(base({ stage: "walls" }), at(5));
    expect(p.stage).toBe("reading");
    expect(p.text).toBe("Читаем планировку");
    expect(p.outcome).toBe("running");
    expect(p.planningDone).toBe(false);
  });
  it("«Планировка готова», даже когда мебель ещё подбирается (поправка владельца TG 2000)", () => {
    const p = planProgress(readDone({ furniture: "pending" }), at(12));
    expect(PLANNING_DONE_TEXT).toBe("Планировка готова");
    expect(p.stage).toBe("furnishing");
    expect(p.label).toBe("Подбираем и расставляем мебель");
    expect(p.planningDone).toBe(true);
    expect(p.text).toBe("Планировка готова — подбираем и расставляем мебель");
    expect(p.waitMinutes).toBe(2);
  });
  it("«Планировка готова», пока собирается 3D-тур", () => {
    const p = planProgress(readDone({ furniture: "none" }), at(12));
    expect(p.stage).toBe("tour");
    expect(p.text).toBe("Планировка готова — собираем 3D-тур");
    expect(p.planningDone).toBe(true);
    expect(p.delayed).toBe(false);
    expect(planProgress(readDone({ furniture: "none" }), at(26)).delayed).toBe(true);
  });
  it("«Планировка готова», пока готовятся фотографии", () => {
    const p = planProgress(readDone({ furniture: "done", tourPublished: true }), at(11));
    expect(p.stage).toBe("photos");
    expect(p.text).toBe("Планировка готова — готовим фотографии комнат");
  });
  it("всё сделано: «Готово», ожидания и задержки нет", () => {
    const p = planProgress(readDone({ furniture: "done", tourPublished: true, photos: "done" }), at(500));
    expect(p.stage).toBe("ready");
    expect(p.outcome).toBe("done");
    expect(p.text).toBe("Готово");
    expect(p.planningDone).toBe(true);
    expect(p.waitMinutes).toBeNull();
    expect(p.delayed).toBe(false);
  });
});

describe("planProgress — ошибка, отмена, срок: этап не теряется", () => {
  it("ошибка во время чтения: остановились на «Читаем планировку», планировка не готова, ожидания нет", () => {
    const p = planProgress(base({ status: "failed", stage: "walls" }), at(500));
    expect(p.stage).toBe("reading");
    expect(p.outcome).toBe("failed");
    expect(p.planningDone).toBe(false);
    expect(p.text).toBe("Не получилось на этапе: Читаем планировку");
    expect(p.waitMinutes).toBeNull();
    expect(p.delayed).toBe(false);
  });
  it("отмена в очереди и срок в очереди", () => {
    expect(planProgress(base({ status: "cancelled", stage: "queued", stages: [{ stage: "queued", at: iso(0) }] }), at(1)).text).toBe("Отменено на этапе: Ждёт очереди");
    expect(planProgress(base({ status: "expired", stage: "queued", stages: [{ stage: "queued", at: iso(0) }] }), at(1)).text).toBe("Срок вышел на этапе: Ждёт очереди");
  });
  it("планировка закончена, а 3D сломался: «Планировка готова», не «ошибка»", () => {
    const p = planProgress(readDone({ status: "failed", furniture: "none" }), at(12));
    expect(p.stage).toBe("tour");
    expect(p.outcome).toBe("failed");
    expect(p.planningDone).toBe(true);
    expect(p.text).toBe("Планировка готова, но дальше не получилось — чиним");
    expect(p.waitMinutes).toBeNull();
    expect(p.delayed).toBe(false);
  });
  it("планировка закончена, дальше отмена или срок", () => {
    expect(planProgress(readDone({ status: "cancelled", furniture: "none" }), at(12)).text).toBe("Планировка готова, но дальше отменено");
    expect(planProgress(readDone({ status: "expired", furniture: "none" }), at(12)).text).toBe("Планировка готова, но дальше срок вышел");
  });
});

describe("planProgress — шаги для кабинета", () => {
  const states = (p: ReturnType<typeof planProgress>): string[] => p.steps.map((s) => s.state);
  it("семь шагов по порядку со словами", () => {
    const p = planProgress(base(), at(2));
    expect(p.steps.map((s) => s.id)).toEqual(["accepted", "queued", "reading", "furnishing", "tour", "photos", "ready"]);
    expect(p.steps.map((s) => s.label)).toEqual(["Принято", "Ждёт очереди", "Читаем планировку", "Подбираем и расставляем мебель", "Собираем 3D-тур", "Готовим фотографии комнат", "Готово"]);
  });
  it("идёт чтение: позади сделано, сейчас чтение, впереди всё остальное", () => {
    expect(states(planProgress(base(), at(2)))).toEqual(["done", "done", "now", "next", "next", "next", "next"]);
  });
  it("без мебели и без фотографий: эти шаги «пропущено» — и позади, и впереди", () => {
    expect(states(planProgress(readDone({ furniture: "none", photos: "none" }), at(12)))).toEqual(["done", "done", "done", "skipped", "now", "skipped", "next"]);
  });
  it("мебель сделана, а фотографий у задания нет: пропущены только фотографии; наоборот — только мебель", () => {
    expect(states(planProgress(readDone({ furniture: "done", photos: "none" }), at(12)))).toEqual(["done", "done", "done", "done", "now", "skipped", "next"]);
    expect(states(planProgress(readDone({ furniture: "none", photos: "pending" }), at(12)))).toEqual(["done", "done", "done", "skipped", "now", "next", "next"]);
  });
  it("готово: все шаги сделаны, пропущенные остаются пропущенными", () => {
    expect(states(planProgress(readDone({ furniture: "none", tourPublished: true, photos: "none" }), at(12)))).toEqual(["done", "done", "done", "skipped", "done", "skipped", "done"]);
    expect(states(planProgress(readDone({ furniture: "done", tourPublished: true, photos: "done" }), at(12)))).toEqual(["done", "done", "done", "done", "done", "done", "done"]);
  });
  it("остановка на этапе: шаг остановки остаётся «now»", () => {
    expect(states(planProgress(base({ status: "failed", stage: "walls" }), at(12)))).toEqual(["done", "done", "now", "next", "next", "next", "next"]);
  });
});

describe("planProgress — плохие данные и чистота", () => {
  it("время создания или записи журнала не дата — ошибка с понятным словом", () => {
    expect(() => planProgress(base({ status: "queued", stage: "queued", stages: [], createdAt: "вчера" }), at(1))).toThrow(/время создания/);
    expect(() => planProgress(base({ stages: [{ stage: "raster", at: "потом" }] }), at(1))).toThrow(/время этапа/);
  });
  it("входные данные не меняются", () => {
    const i = Object.freeze(base({ stages: Object.freeze([{ stage: "raster" as const, at: iso(1) }]) as PlanProgressInput["stages"] }));
    expect(() => planProgress(i, at(5))).not.toThrow();
    expect(i.stages).toHaveLength(1);
  });
});
