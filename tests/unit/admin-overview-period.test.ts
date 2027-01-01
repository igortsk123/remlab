import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { ATTENTION_SPEC, PERIOD_DAYS, PERIOD_METRICS, adminOverview } from "@/contracts/admin-overview";
import { DAY_MS, inWindow, isTestRecord, periodTotals, periodWindow, type PeriodFacts, type PeriodJob, type PeriodOpen } from "@/lib/admin/overview-period";
import { PERIOD_LABEL, TEST_REF_RE } from "@/lib/admin/uploads-view";

// Z3904 · плана Астры №113: итоги периода обзора Админа. Приёмка: общие границы 30 дней, отдельно тестовые записи.
const NOW = new Date("2027-01-01T10:00:00.000Z");
const ago = (ms: number) => new Date(NOW.getTime() - ms).toISOString();
const real = { partnerMode: "live", jobIsTest: false, partnerRef: "obj-1" };
let n = 0;
const job = (p: Partial<PeriodJob> = {}): PeriodJob => ({ id: `j${++n}`, partnerId: "pa", status: "done", createdAt: ago(DAY_MS), ...real, ...p });
const open = (jobId: string, p: Partial<PeriodOpen> = {}): PeriodOpen => ({ jobId, at: ago(DAY_MS), ...real, ...p });
const facts = (jobs: PeriodJob[] = [], opens: PeriodOpen[] = []): PeriodFacts => ({ jobs, opens });
const data = (f: PeriodFacts) => {
  const b = periodTotals(f, NOW).block;
  if (b.state !== "ok") throw new Error(`ждали ok, получили ${b.state}`);
  return b.data;
};
const blockSchema = adminOverview.shape.period_totals;

describe("окно 30 дней", () => {
  it("с «сейчас − 30 суток» по «сейчас», 30 дней, ISO — и подходит под контракт ответа", () => {
    const w = periodWindow(NOW);
    expect(PERIOD_DAYS).toBe(30);
    expect(w.days).toBe(30);
    expect(w.to).toBe("2027-01-01T10:00:00.000Z");
    expect(w.from).toBe("2026-12-02T10:00:00.000Z");
    expect(Date.parse(w.to) - Date.parse(w.from)).toBe(30 * DAY_MS);
    expect(adminOverview.shape.period.safeParse(w).success).toBe(true);
  });
  it("обе границы входят, на миллисекунду снаружи — нет; не дата — нет", () => {
    const w = periodWindow(NOW);
    expect(inWindow(w.from, w)).toBe(true);
    expect(inWindow(w.to, w)).toBe(true);
    expect(inWindow(new Date(Date.parse(w.from) - 1), w)).toBe(false);
    expect(inWindow(new Date(Date.parse(w.to) + 1), w)).toBe(false);
    expect(inWindow("вчера", w)).toBe(false);
    expect(() => periodWindow(new Date("нет"))).toThrow(/periodWindow: now — не дата/);
  });
  it("окно одно на все плитки: задание старше 30 суток не в «планировках», «тур открыли» и «активных партнёрах» — но стоящая очередь остаётся очередью", () => {
    const old = job({ id: "old", createdAt: ago(31 * DAY_MS), status: "queued", partnerId: "pz" });
    const oldRun = job({ id: "old-run", createdAt: ago(40 * DAY_MS), status: "running", partnerId: "py" });
    const d = data(facts([old, oldRun, job({ id: "new" })], [open("old", { at: ago(31 * DAY_MS) }), open("new")]));
    expect(d.running).toEqual({ value: 1, test: 0 });   // «в работе сейчас» — тоже не по окну
    expect(d.plans).toEqual({ value: 1, test: 0 });
    expect(d.tour_opened).toEqual({ value: 1, test: 0 });
    expect(d.active_partners).toEqual({ value: 1, test: 0 });
    expect(d.queued).toEqual({ value: 1, test: 0 });   // «в очереди сейчас» — не по окну
  });
  it("границы работают на каждой плитке: ровно 30 суток назад — внутри, на миллисекунду раньше — снаружи", () => {
    const edge = 30 * DAY_MS;
    const inside = job({ id: "in", createdAt: ago(edge), partnerId: "p-in" });
    const outside = job({ id: "out", createdAt: ago(edge + 1), partnerId: "p-out" });
    const d = data(facts([inside, outside], [open("in", { at: ago(edge) }), open("out", { at: ago(edge + 1) })]));
    expect(d.plans.value).toBe(1);
    expect(d.tour_opened.value).toBe(1);
    expect(d.active_partners.value).toBe(1);
  });
});

describe("тестовые записи — отдельно", () => {
  it("тестовая — режим компании test, признак задания или номер объявления z130-/test-…; настоящие в итог не смешиваются", () => {
    const f = facts([
      job({ id: "r1" }), job({ id: "r2" }),
      job({ id: "t1", partnerMode: "test" }),
      job({ id: "t2", jobIsTest: true }),
      job({ id: "t3", partnerRef: "z3904-proba" }),
    ]);
    expect(data(f).plans).toEqual({ value: 2, test: 3 });
  });
  it("правило — то же, что в списке «Все загрузки»: та же регулярка, тот же запрос", () => {
    for (const ref of ["z130-x", "Z3904 7", "test-1", "TEST_2", "proba-3", "probe 4", "stend-5"]) expect(isTestRecord({ ...real, partnerRef: ref }), ref).toBe(true);
    for (const ref of ["testing", "proba1", "zz1-x", "obj-test", "z-1", "", null]) expect(isTestRecord({ ...real, partnerRef: ref }), String(ref)).toBe(false);
    expect(isTestRecord({ partnerMode: null, jobIsTest: false, partnerRef: null })).toBe(false);
    expect(isTestRecord({ partnerMode: "live", jobIsTest: false, partnerRef: null })).toBe(false);
    const sql = readFileSync("lib/admin/uploads.ts", "utf8");
    expect(sql).toContain("(coalesce(p.mode, '') = 'test' or j.is_test or coalesce(j.partner_ref, '') ~* ${TEST_REF_RE})");
    expect(TEST_REF_RE).toBe("^(z[0-9]+|test|proba|probe|stend)[-_ ]");
  });
  it("«в работе» и «в очереди» тоже делятся на настоящие и тестовые, считаются по статусу сейчас", () => {
    const d = data(facts([
      job({ status: "running" }), job({ status: "running", jobIsTest: true }),
      job({ status: "queued" }), job({ status: "queued" }), job({ status: "queued", partnerMode: "test" }),
      job({ status: "done" }), job({ status: "failed" }), job({ status: "revoked" }), job({ status: "cancelled" }), job({ status: "expired" }),
    ]));
    expect(d.running).toEqual({ value: 1, test: 1 });
    expect(d.queued).toEqual({ value: 2, test: 1 });
  });
  it("«тур открыли»: тестовое задание — в test; хоть одно тестовое открытие делает задание тестовым", () => {
    const d = data(facts([job({ id: "a" }), job({ id: "b", jobIsTest: true })], [open("a"), open("b", { jobIsTest: true }), open("c"), open("c", { partnerRef: "test-9" }), open("d", { partnerMode: "test" }), open("d")]));
    expect(d.tour_opened).toEqual({ value: 1, test: 3 });   // «d»: тестовая запись первой, настоящая последней — задание всё равно тестовое
  });
  it("«активных партнёров»: только с тестовыми заданиями — в test; и с настоящими, и с тестовыми — только в value", () => {
    const d = data(facts([
      job({ partnerId: "solo-real" }), job({ partnerId: "solo-real" }),
      job({ partnerId: "solo-test", jobIsTest: true }),
      job({ partnerId: "both" }), job({ partnerId: "both", jobIsTest: true }),
    ]));
    expect(d.active_partners).toEqual({ value: 2, test: 1 });
  });
});

describe("плитки", () => {
  it("«тур открыли» — разные задания, а не число открытий", () => {
    const d = data(facts([job({ id: "a" })], [open("a"), open("a"), open("a"), open("b"), open("b")]));
    expect(d.tour_opened).toEqual({ value: 2, test: 0 });
  });
  it("«активных партнёров» — разные компании; проба без компании (`/try`) не компания", () => {
    const d = data(facts([job({ partnerId: "pa" }), job({ partnerId: "pa" }), job({ partnerId: "pb" }), job({ partnerId: null })]));
    expect(d.active_partners).toEqual({ value: 2, test: 0 });
    expect(d.plans.value).toBe(4);
  });
  it("одно и то же задание в двух строках — одно задание", () => {
    const a = job({ id: "dup", status: "running" });
    const d = data(facts([a, { ...a }, { ...a }], [open("dup"), open("dup")]));
    expect(d.plans.value).toBe(1);
    expect(d.running.value).toBe(1);
    expect(d.active_partners.value).toBe(1);
  });
  it("все пять показателей на месте, в порядке контракта, и подходят под схему блока", () => {
    const b = periodTotals(facts([job()], [open("x")]), NOW).block;
    expect(b.state).toBe("ok");
    expect(blockSchema.safeParse(b).success).toBe(true);
    if (b.state === "ok") expect(Object.keys(b.data)).toEqual([...PERIOD_METRICS]);
  });
});

describe("пусто / есть данные", () => {
  it("ничего нет — состояние empty (без `data`), и оно подходит под схему блока", () => {
    for (const f of [facts(), facts([job({ id: "old", createdAt: ago(40 * DAY_MS), status: "done" })], [open("old", { at: ago(40 * DAY_MS) })])]) {
      const b = periodTotals(f, NOW).block;
      expect(b).toEqual({ state: "empty" });
      expect(blockSchema.safeParse(b).success).toBe(true);
    }
  });
  it("одни тестовые записи — это не «пусто»: блок ok, настоящих 0, тестовых больше нуля", () => {
    const d = data(facts([job({ jobIsTest: true })]));
    expect(d.plans).toEqual({ value: 0, test: 1 });
  });
  it("очередь старше окна без загрузок за 30 дней — тоже не «пусто» (очередь стоит сейчас)", () => {
    const d = data(facts([job({ createdAt: ago(45 * DAY_MS), status: "queued" })]));
    expect(d.plans).toEqual({ value: 0, test: 0 });
    expect(d.queued).toEqual({ value: 1, test: 0 });
  });
});

describe("связь со списком «Все загрузки»", () => {
  it("границы те же: тридцать суток в запросе списка, ярлык «30 дней», ссылка карточки «Ошибки загрузки» ведёт на period=30d", () => {
    expect(readFileSync("lib/admin/uploads.ts", "utf8")).toContain(`"30d": sql\`(now() - interval '${PERIOD_DAYS} days')\``);
    expect(PERIOD_LABEL["30d"]).toBe(`${PERIOD_DAYS} дней`);
    expect(ATTENTION_SPEC.upload_errors.link.query.period).toBe("30d");
  });
  it("вход не меняется; каждый вызов — новый результат", () => {
    const f = facts([Object.freeze(job({ id: "fz" }))], [Object.freeze(open("fz"))]);
    Object.freeze(f.jobs); Object.freeze(f.opens);
    const a = periodTotals(f, NOW), b = periodTotals(f, NOW);
    expect(a).toEqual(b);
    expect(a.block).not.toBe(b.block);
    expect(a.window).not.toBe(b.window);
  });
});
