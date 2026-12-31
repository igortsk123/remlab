import { describe, expect, it } from "vitest";
import {
  planExamIstoriya,
  planExamItem,
  planExamItogi,
  planExamRaznost,
  planExamRezultatPlana,
  planExamRun,
  planExamSpisokOut,
  type PlanExamItem,
} from "@/contracts/plan-exam";

// Контракт «Экзамен планов» (М12a, Z3045): идентификатор прогона, итоги «поймали / пропустили / зря», история по неделям, результат по плану.

const item = (n: number, verdikt: PlanExamItem["verdikt"], over: Partial<PlanExamItem> = {}): PlanExamItem => ({
  plan_id: `plan-${String(n).padStart(4, "0")}`,
  verdikt,
  prichina: verdikt === "propustili" || verdikt === "zrya" ? "комнаты не сошлись с объявлением" : null,
  foto_est: true,
  nekorrektna_job_id: null,
  ...over,
});
const itogi = (p: number, pr: number, z: number, v: number, b: number) => ({ plans: p + pr + z + v + b, poymali: p, propustili: pr, zrya: z, verno: v, bez_rezultata: b });
const run = (over: Record<string, unknown> = {}) => ({
  id: "run-20261231",
  vid: "raspoznavanie",
  nachat: "2026-12-31T10:00:00Z",
  istochnik: "eval-ru.json",
  predydushchij_id: null,
  itogi: itogi(1, 1, 1, 1, 1),
  items: [item(1, "poymali"), item(2, "propustili"), item(3, "zrya"), item(4, "verno"), item(5, "bez_rezultata", { foto_est: false })],
  ...over,
});

describe("plan-exam: итоги", () => {
  it("plans — сумма показателей; ноль прогонов-плана допустим", () => {
    expect(planExamItogi.safeParse(itogi(2, 1, 1, 3, 0)).success).toBe(true);
    expect(planExamItogi.safeParse(itogi(0, 0, 0, 0, 0)).success).toBe(true);
  });
  it("сумма не сошлась, отрицательное, дробное, лишнее поле — отказ", () => {
    expect(planExamItogi.safeParse({ ...itogi(1, 1, 1, 1, 1), plans: 4 }).success).toBe(false);
    expect(planExamItogi.safeParse({ ...itogi(1, 1, 1, 1, 1), zrya: -1, plans: 3 }).success).toBe(false);
    expect(planExamItogi.safeParse({ ...itogi(1, 1, 1, 1, 1), zrya: 1.5 }).success).toBe(false);
    expect(planExamItogi.safeParse({ ...itogi(1, 1, 1, 1, 1), lishnee: 1 }).success).toBe(false);
  });
});

describe("plan-exam: карточка плана", () => {
  it("«без картинки» и «без результата» — обычные состояния, причина у них не обязательна", () => {
    expect(planExamItem.safeParse(item(1, "bez_rezultata", { foto_est: false })).success).toBe(true);
    expect(planExamItem.safeParse(item(2, "verno")).success).toBe(true);
  });
  it("у ошибки (пропустили, зря) причина обязательна; у «поймали» — нет", () => {
    expect(planExamItem.safeParse(item(1, "propustili", { prichina: null })).success).toBe(false);
    expect(planExamItem.safeParse(item(1, "zrya", { prichina: null })).success).toBe(false);
    expect(planExamItem.safeParse(item(1, "poymali", { prichina: null })).success).toBe(true);
  });
  it("неизвестный вердикт, пустая причина, плохой plan_id — отказ", () => {
    expect(planExamItem.safeParse({ ...item(1, "verno"), verdikt: "ok" }).success).toBe(false);
    expect(planExamItem.safeParse(item(1, "zrya", { prichina: "" })).success).toBe(false);
    expect(planExamItem.safeParse(item(1, "verno", { plan_id: "a b" })).success).toBe(false);
  });
  it("связь с некорректным заданием /try — по идентификатору или null", () => {
    expect(planExamItem.safeParse(item(1, "poymali", { nekorrektna_job_id: "KosF83045qBdk4-FhfOi0Q" })).success).toBe(true);
    expect(planExamItem.safeParse(item(1, "poymali", { nekorrektna_job_id: "" })).success).toBe(false);
  });
});

describe("plan-exam: прогон", () => {
  it("целый прогон с идентификатором, итогами и карточками проходит", () => {
    const r = planExamRun.safeParse(run());
    expect(r.success).toBe(true);
  });
  it("экзамен расстановки в этот контракт не входит: vid только raspoznavanie", () => {
    expect(planExamRun.safeParse(run({ vid: "rasstanovka" })).success).toBe(false);
  });
  it("итоги не совпали с карточками — отказ (число и разбивка)", () => {
    expect(planExamRun.safeParse(run({ items: [item(1, "poymali")] })).success).toBe(false);
    const r = planExamRun.safeParse(run({ itogi: itogi(2, 0, 1, 1, 1) }));
    expect(r.success).toBe(false);
  });
  it("повтор plan_id и сравнение прогона с самим собой — отказ", () => {
    const items = [item(1, "poymali"), item(1, "poymali")];
    expect(planExamRun.safeParse(run({ items, itogi: itogi(2, 0, 0, 0, 0) })).success).toBe(false);
    expect(planExamRun.safeParse(run({ predydushchij_id: "run-20261231" })).success).toBe(false);
  });
  it("предыдущий прогон и время: id по маске, время ISO со сдвигом", () => {
    expect(planExamRun.safeParse(run({ predydushchij_id: "run-20261224" })).success).toBe(true);
    expect(planExamRun.safeParse(run({ id: "x" })).success).toBe(false);
    expect(planExamRun.safeParse(run({ nachat: "вчера" })).success).toBe(false);
  });
});

describe("plan-exam: список, история, результат по плану", () => {
  it("список — прогоны без карточек; строка с карточками отклоняется (strict)", () => {
    const kratko = { ...run(), items: undefined };
    delete kratko.items;
    expect(planExamSpisokOut.safeParse({ runs: [kratko] }).success).toBe(true);
    expect(planExamSpisokOut.safeParse({ runs: [run()] }).success).toBe(false);
    expect(planExamSpisokOut.safeParse({ runs: [] }).success).toBe(true);
  });
  it("история по неделям: ISO-неделя ГГГГ-Wнн", () => {
    const n = { nedelya: "2026-W53", run_id: "run-20261231", itogi: itogi(1, 0, 0, 1, 0) };
    expect(planExamIstoriya.safeParse({ nedeli: [n] }).success).toBe(true);
    expect(planExamIstoriya.safeParse({ nedeli: [{ ...n, nedelya: "2026-W54" }] }).success).toBe(false);
    expect(planExamIstoriya.safeParse({ nedeli: [{ ...n, nedelya: "2026-12-31" }] }).success).toBe(false);
  });
  it("результат по плану: прошлый вердикт — вердикт или null (плана в прошлом прогоне не было)", () => {
    const ok = { run_id: "run-20261231", item: item(2, "propustili"), proshlyj: "poymali" };
    expect(planExamRezultatPlana.safeParse(ok).success).toBe(true);
    expect(planExamRezultatPlana.safeParse({ ...ok, proshlyj: null }).success).toBe(true);
    expect(planExamRezultatPlana.safeParse({ ...ok, proshlyj: "ne-znayu" }).success).toBe(false);
  });
});

describe("plan-exam: сравнение с предыдущим", () => {
  it("разность по каждому показателю; нет предыдущего — null", () => {
    expect(planExamRaznost(itogi(3, 1, 0, 6, 0), itogi(2, 2, 1, 5, 0))).toEqual({ plans: 0, poymali: 1, propustili: -1, zrya: -1, verno: 1, bez_rezultata: 0 });
    expect(planExamRaznost(itogi(1, 0, 0, 0, 0), null)).toBeNull();
  });
});
