import { existsSync, readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import {
  ADMIN_SECTIONS,
  ATTENTION_KINDS,
  ATTENTION_SPEC,
  LOW_LEFT_SHARE,
  OVERVIEW_BLOCKS,
  OVERVIEW_BLOCK_IDS,
  PERIOD_DAYS,
  PERIOD_METRICS,
  PERIOD_SPEC,
  RESPONSE_BLOCK_KEYS,
  UNIT_LABEL,
  UPLOAD_STATUSES,
  adminOverview,
  overviewUnit,
  type AdminOverview,
} from "@/contracts/admin-overview";
import { PERIOD_LABEL, STATUS_LABEL, parseQuery } from "@/lib/admin/uploads-view";

// Z3817 · плана Астры №111: контракт обзора Админа (M1). Приёмка плана: у каждого блока есть источник, единица измерения и состояние «нет данных».

const T = "2027-01-01T10:00:00Z";
const link = { section: "partners", query: { filter: "package_ended" } } as const;
const period = { from: "2026-12-02T10:00:00Z", to: T, days: 30 } as const;
const zero = { value: 0, test: 0 };
const metrics = { plans: { value: 120, test: 4 }, tour_opened: { value: 37, test: 0 }, running: zero, queued: { value: 2, test: 0 }, active_partners: { value: 9, test: 1 } };

/** Полный ответ: все шесть блоков с данными (числа — как в макете M1). */
const full = (): AdminOverview => ({
  generated_at: T,
  period,
  partners_total: 12,
  attention: {
    state: "ok",
    data: [
      { kind: "package_ended", count: 2, partners: [{ id: "p1", name: "Мебель-Юг" }, { id: "p2", name: "Домовой" }], last_at: null, link },
      { kind: "upload_errors", count: 4, partners: [], last_at: "2027-01-01T08:00:00Z", link: { section: "uploads", query: { status: "failed", period: "30d" } } },
    ],
  },
  period_totals: { state: "ok", data: metrics },
  invoices: { state: "ok", data: { count: 1, qty: 500, link: { section: "scheta", query: { filter: "open" } } } },
  limited: { state: "ok", data: { limited: [{ id: "p3", name: "Уют-Центр" }], stopped: [], link: { section: "partners", query: { filter: "limited" } } } },
  recent_uploads: { state: "ok", data: [{ id: "j1", partner: "Мебель-Юг", status: "done", at: T, is_test: false }, { id: "j2", partner: null, status: "failed", at: T, is_test: true }] },
  system: { state: "ok", data: [{ id: "a1", text: "Очередь стоит 20 минут", since: T }] },
});

/** Данных нет ни в одном блоке, но партнёры есть (спокойный день). */
const quiet = (): AdminOverview => ({
  ...full(),
  attention: { state: "empty" },
  period_totals: { state: "empty" },
  invoices: { state: "empty" },
  limited: { state: "empty" },
  recent_uploads: { state: "empty" },
  system: { state: "empty" },
});

describe("admin-overview · у каждого блока есть источник, единица и состояние «нет данных»", () => {
  it.each(OVERVIEW_BLOCK_IDS)("блок %s описан полностью", (id) => {
    const b = OVERVIEW_BLOCKS[id];
    expect(b.id).toBe(id);
    expect(b.title.trim().length).toBeGreaterThan(0);
    expect(b.sources.length).toBeGreaterThan(0);
    for (const s of b.sources) expect(s).toMatch(/^[a-z_]+$/);
    expect(overviewUnit.options).toContain(b.unit);
    expect(UNIT_LABEL[b.unit].length).toBeGreaterThan(0);
    expect(b.empty.trim().length).toBeGreaterThan(0);
    expect(b.error.trim().length).toBeGreaterThan(0);
    expect(b.error).toContain("Остальное обновлено");
  });

  it("блоков ровно шесть, и у каждого есть своя запись в ответе", () => {
    expect(OVERVIEW_BLOCK_IDS).toHaveLength(6);
    expect(Object.keys(OVERVIEW_BLOCKS).sort()).toEqual([...OVERVIEW_BLOCK_IDS].sort());
    expect(Object.keys(RESPONSE_BLOCK_KEYS).sort()).toEqual([...OVERVIEW_BLOCK_IDS].sort());
    const keys = Object.keys(adminOverview.shape);
    for (const id of OVERVIEW_BLOCK_IDS) expect(keys, id).toContain(RESPONSE_BLOCK_KEYS[id]);
  });

  it("у каждой карточки внимания и каждой плитки периода есть единица, источник и подпись", () => {
    for (const k of ATTENTION_KINDS) {
      const s = ATTENTION_SPEC[k];
      expect(s.label.length, k).toBeGreaterThan(0);
      expect(overviewUnit.options, k).toContain(s.unit);
      expect(s.source.length, k).toBeGreaterThan(0);
    }
    expect(PERIOD_METRICS).toHaveLength(5);
    for (const m of PERIOD_METRICS) {
      const s = PERIOD_SPEC[m];
      expect(s.label.length, m).toBeGreaterThan(0);
      expect(overviewUnit.options, m).toContain(s.unit);
      expect(s.source.length, m).toBeGreaterThan(0);
    }
  });
});

describe("admin-overview · ответ: данные, «нет данных», ошибка блока", () => {
  it("полный ответ проходит схему", () => {
    const r = adminOverview.safeParse(full());
    expect(r.success, JSON.stringify(r.error?.issues)).toBe(true);
  });

  it("«нет данных» в каждом блоке — отдельное состояние empty, а не нули и пустые массивы", () => {
    expect(adminOverview.safeParse(quiet()).success).toBe(true);
    const lnk = { section: "scheta", query: {} };
    const пустые = {
      attention: [],
      recent_uploads: [],
      system: [],
      invoices: { count: 0, qty: 0, link: lnk },
      limited: { limited: [], stopped: [], link: lnk },
    } as const;
    for (const [key, data] of Object.entries(пустые)) {
      expect(adminOverview.safeParse({ ...full(), [key]: { state: "ok", data } }).success, `${key}: ok с пустыми данными`).toBe(false);
    }
  });

  it("один блок не получился, остальные обновились (макет «Загрузки не получены»)", () => {
    const r = adminOverview.safeParse({ ...full(), recent_uploads: { state: "error" } });
    expect(r.success).toBe(true);
  });

  it("партнёров нет совсем: ответ задаёт пустой экран (partners_total = 0) и все блоки empty", () => {
    const r = adminOverview.safeParse({ ...quiet(), partners_total: 0 });
    expect(r.success).toBe(true);
  });

  it.each([
    ["окно не 30 дней", { ...full(), period: { ...period, days: 7 } }],
    ["нет одной плитки периода", { ...full(), period_totals: { state: "ok", data: { ...metrics, queued: undefined } } }],
    // Круг 2 (CR p16, Q7): ключ плитки именно ПРОПУЩЕН, а не равен undefined, и лишний ключ не допускается — плиток ровно пять.
    ["плитка периода пропущена целиком (ключа queued нет)", { ...full(), period_totals: { state: "ok", data: Object.fromEntries(Object.entries(metrics).filter(([k]) => k !== "queued")) } }],
    ["лишняя плитка периода (шестой ключ)", { ...full(), period_totals: { state: "ok", data: { ...metrics, refunds: { value: 1, test: 0 } } } }],
    ["плитки периода пустым объектом", { ...full(), period_totals: { state: "ok", data: {} } }],
    // Круг 2 (CR p16, Q2): у каждой карточки внимания ссылка с отбором списка обязательна.
    ["карточка внимания без ссылки", { ...full(), attention: { state: "ok", data: [{ kind: "low_left", count: 2, partners: [], last_at: null }] } }],
    ["плитка без разбивки на тестовые", { ...full(), period_totals: { state: "ok", data: { ...metrics, plans: { value: 3 } } } }],
    ["отрицательное число", { ...full(), period_totals: { state: "ok", data: { ...metrics, plans: { value: -1, test: 0 } } } }],
    ["карточка внимания с нулём", { ...full(), attention: { state: "ok", data: [{ kind: "low_left", count: 0, partners: [], last_at: null, link }] } }],
    ["в подписи больше трёх партнёров", { ...full(), attention: { state: "ok", data: [{ kind: "low_left", count: 5, partners: [1, 2, 3, 4].map((n) => ({ id: `p${n}`, name: `П${n}` })), last_at: null, link }] } }],
    ["неизвестный вид карточки", { ...full(), attention: { state: "ok", data: [{ kind: "other", count: 1, partners: [], last_at: null, link }] } }],
    ["больше пяти последних загрузок", { ...full(), recent_uploads: { state: "ok", data: Array.from({ length: 6 }, (_, i) => ({ id: `j${i}`, partner: null, status: "done", at: T, is_test: false })) } }],
    ["неизвестный статус загрузки", { ...full(), recent_uploads: { state: "ok", data: [{ id: "j1", partner: null, status: "ready", at: T, is_test: false }] } }],
    ["ссылка в неизвестный раздел", { ...full(), invoices: { state: "ok", data: { count: 1, qty: 1, link: { section: "secret", query: {} } } } }],
    ["дата не ISO", { ...full(), generated_at: "вчера" }],
    ["ok без данных", { ...full(), system: { state: "ok" } }],
  ])("нарушение отвергается: %s", (_имя, bad) => {
    expect(adminOverview.safeParse(bad).success).toBe(false);
  });
});

describe("admin-overview · круг 2 (CR p16): литералы, которые не должны тихо меняться", () => {
  it("Q4: разделы Админа в ссылках — ровно четыре, «Журнал просмотров» (journal) не исчезает", () => {
    expect([...ADMIN_SECTIONS]).toEqual(["partners", "scheta", "uploads", "journal"]);
  });

  it("Q8: единица каждой карточки внимания задана: заявка на пополнение — «планы», тревоги («alarms») только у блока «Система»", () => {
    expect(Object.fromEntries(ATTENTION_KINDS.map((k) => [k, ATTENTION_SPEC[k].unit]))).toEqual({
      package_ended: "partners",
      low_left: "partners",
      topup_request: "plans",
      upload_errors: "uploads",
    });
    expect(OVERVIEW_BLOCKS.system.unit).toBe("alarms");
    for (const id of OVERVIEW_BLOCK_IDS) if (id !== "system") expect(OVERVIEW_BLOCKS[id].unit, id).not.toBe("alarms");
  });

  it("у каждой карточки внимания в описании есть ссылка с отбором списка", () => {
    for (const k of ATTENTION_KINDS) expect(Object.keys(ATTENTION_SPEC[k].link.query).length, k).toBeGreaterThan(0);
  });
});

describe("admin-overview · цифры обзора и списков совпадают (план, раздел 04)", () => {
  it("ссылки ведут в существующие разделы Админа", () => {
    for (const s of ADMIN_SECTIONS) expect(existsSync(`app/admin/(kabinet)/${s}/page.tsx`), s).toBe(true);
    const sections = [...ATTENTION_KINDS.map((k) => ATTENTION_SPEC[k].link.section)];
    for (const s of sections) expect(ADMIN_SECTIONS).toContain(s);
  });

  it("«Ошибки загрузки» ведут в «Все загрузки» ровно с отбором «ошибка, 30 дней» — его понимает разбор списка загрузок", () => {
    const q = parseQuery(new URLSearchParams(ATTENTION_SPEC.upload_errors.link.query));
    expect(q.status).toBe("failed");
    expect(q.period).toBe("30d");
  });

  it("окно обзора = «30 дней» списка загрузок, а порог «мало осталось» = 15 % из правила пакета", () => {
    expect(PERIOD_DAYS).toBe(30);
    expect(PERIOD_LABEL["30d"]).toBe("30 дней");
    expect(LOW_LEFT_SHARE).toBe(0.15);
    expect(readFileSync("lib/admin/package.ts", "utf8")).toContain("при 15 %");
  });

  it("статусы загрузки в обзоре — ровно статусы «Все загрузки»", () => {
    expect([...UPLOAD_STATUSES].sort()).toEqual(Object.keys(STATUS_LABEL).sort());
  });
});
