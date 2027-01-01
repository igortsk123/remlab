import { readFileSync } from "node:fs";
import path from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { buyerTrackOn, recordBuyer } from "@/lib/usage/buyer";
import { MemoryUsageStore, type JobInfo } from "@/lib/usage/store";
import { buyerTrackSwitch } from "@/lib/usage/tour-beacon";
import type { AdminUsage, LinkLine } from "@/lib/usage/admin-report";
import { DEFAULT_FILTERS, modeOf, tilesOf, type Filters } from "@/lib/usage/admin-view";

// Z4063 (план Астры №85): в «Админ → Ссылки покупателей» три разные «пустоты» не путаются:
//   • НЕТ ПОСЕЩЕНИЙ — ссылки есть, визитов 0: экран с данными (плитки «0», «—»), а не «пусто»;
//   • СБОР НЕ ВКЛЮЧЁН / ещё ничего не было — ни ссылок, ни визитов и фильтры не тронуты: «Здесь появятся визиты покупателей» (про кнопку владельца), а при включённых фильтрах — «Ничего не нашлось»;
//   • ОШИБКА ИСТОЧНИКА — ручка отвечает 500 без сводки (а не 200 с нулями, который экран нарисовал бы как «пусто»); экран показывает «Не получилось загрузить» + «Повторить».
// Чистые функции, показ на сервере (renderToStaticMarkup), ручка с подменённым источником, журнал на памяти. Базы нет.

(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);
const V = await import("@/components/usage/SsylkiView");

vi.mock("@/lib/ratelimit/http", () => ({ guard: async () => null }));
const adminState = vi.hoisted(() => ({ admin: true, boom: false }));
vi.mock("@/lib/admin/session", () => ({ isAdminRequest: async () => adminState.admin }));
vi.mock("@/lib/usage/admin-report", async (orig) => {
  const real = await orig<typeof import("@/lib/usage/admin-report")>();
  return { ...real, buildAdminUsage: async (...a: Parameters<typeof real.buildAdminUsage>) => { if (adminState.boom) throw new Error("источник недоступен: connect ECONNREFUSED 10.0.0.5:5432"); return real.buildAdminUsage(...a); } };
});

const line = (o: Partial<LinkLine> = {}): LinkLine => ({
  id: "kq7f2m00-0000-4000-8000-000000000001", partner: "Студия «Лофт»", partnerId: "p1", agent: "anna.k", channel: "Кабинет", createdAt: "2026-12-28T10:12:00Z", expiresAt: null, published: true, test: false,
  visits: 0, repeatVisits: 0, activeSec: 0, rooms: 0, replaces: 0, shop: 0, copied: false, lastVisitAt: null, link: null, ...o,
} as LinkLine);
const SUM = { created: 3, done: 3, failed: 0, published: 3, refunded: 0, withVisit: 0, withShop: 0, visits: 0, repeatVisits: 0, rooms: 0, medianActiveSec: null, efficiency: { published: 100, visited: 0, shop: 0 }, fewData: true, links: 3 };
const usage = (o: Partial<AdminUsage> = {}): AdminUsage => ({
  ok: true, window: { from: "2026-12-01", to: "2026-12-30" }, caption: "Считаем ссылки и визиты, а не людей. Переход в магазин — не покупка.", test: false, partner: null,
  summary: SUM, devices: { mobile: 0, tablet: 0, desktop: 0, unknown: 0 },
  funnel: [{ key: "published", n: 3, ofPrev: null, ofPublished: null }, { key: "visited", n: 0, ofPrev: 0, ofPublished: 0 }, { key: "viewed", n: 0, ofPrev: 0, ofPublished: 0 }, { key: "replaced", n: 0, ofPrev: 0, ofPublished: 0 }, { key: "shop", n: 0, ofPrev: 0, ofPublished: 0 }],
  days: Array.from({ length: 14 }, (_, i) => ({ day: `2026-12-${String(17 + i).padStart(2, "0")}`, created: i === 11 ? 3 : 0, visits: 0 })),
  partnerOptions: [{ id: "p1", name: "Студия «Лофт»" }], agentOptions: [{ id: 7, label: "anna.k" }],
  table: [line(), line({ id: "w5hn1r00-0000-4000-8000-000000000002" }), line({ id: "x9pq3s00-0000-4000-8000-000000000003" })], tableMore: 0,
  limits: { table: 100, links: 5000, visits: 20000 }, truncated: { links: false, visits: false }, ...o,
} as unknown as AdminUsage);
/** Вообще ничего: ни ссылок, ни визитов. */
const nothing = (): AdminUsage => usage({ table: [], summary: { ...SUM, created: 0, done: 0, published: 0, links: 0, fewData: true }, funnel: [], days: [] });
const body = (u: AdminUsage, f: Filters = DEFAULT_FILTERS): string => html(React.createElement(V.SsylkiBody, { data: u, f, set: () => {}, reset: () => {}, more: () => {} }));

const FIRST = "Здесь появятся визиты покупателей";
const FOUND = "Ничего не нашлось";
const ERR = "Не получилось загрузить";

describe("1. нет посещений: ссылки есть, визитов 0 — это данные, а не «пусто»", () => {
  it("состояние — data; плитки честно «0» и «—», а не пустое место", () => {
    expect(modeOf(usage(), DEFAULT_FILTERS)).toBe("data");
    expect(modeOf(usage({ table: [] }), DEFAULT_FILTERS), "ссылки сосчитаны, строк таблицы нет — всё равно данные").toBe("data");
    expect(modeOf(usage({ summary: { ...SUM, links: 0 } }), DEFAULT_FILTERS), "строки таблицы есть — данные").toBe("data");
    expect(tilesOf(usage()).map((t) => [t.key, t.value])).toEqual([["visits", "0"], ["repeat", "0"], ["median", "—"], ["devices", "—"]]);
  });
  it("и при фильтре (другой период, компания) — тоже данные, пока ссылки есть", () => {
    for (const f of [{ ...DEFAULT_FILTERS, partner: "p1" }, { ...DEFAULT_FILTERS, days: 7 }, { ...DEFAULT_FILTERS, test: true }]) expect(modeOf(usage(), f)).toBe("data");
  });
  it("экран: таблица ссылок с нулями и прочерком вместо последнего визита; плашка «данных пока мало»; без текстов «пусто» и «ошибка»", () => {
    const h = body(usage());
    expect(h).toContain("Ссылки покупателей");
    expect(h).toContain("kq7f2m00");
    expect(h).toContain("Данных пока мало");
    expect(h).not.toContain(FIRST);
    expect(h).not.toContain(FOUND);
    expect(h).not.toContain(ERR);
  });
  it("ссылки есть, но ни одной — с визитом: всё равно данные; одна ссылка с визитом — тоже данные, с числом", () => {
    const one = usage({ summary: { ...SUM, visits: 2, withVisit: 1, medianActiveSec: 60 }, table: [line({ visits: 2, activeSec: 60, lastVisitAt: "2026-12-29T14:20:00Z" })] });
    expect(modeOf(one, DEFAULT_FILTERS)).toBe("data");
    expect(tilesOf(one)[0]!.value).toBe("2");
    expect(body(one)).not.toContain(FIRST);
  });
});

describe("2. сбор не включён / данных ещё не было: «появятся визиты», а с фильтром — «ничего не нашлось»", () => {
  it("ни ссылок, ни визитов и фильтры по умолчанию — «пусто впервые» с текстом про кнопку владельца и дорогой в «Все загрузки»", () => {
    expect(modeOf(nothing(), DEFAULT_FILTERS)).toBe("first-empty");
    const h = body(nothing());
    expect(h).toContain(FIRST);
    expect(h).toContain("сбор включается кнопкой владельца");
    expect(h).toContain("/admin/uploads");
    expect(h).not.toContain(FOUND);
    expect(h).not.toContain("Ссылки покупателей");
    expect(h).not.toContain(ERR);
  });
  it("любой изменённый фильтр (компания, сотрудник, период, тестовые) — «ничего не нашлось» с кнопкой сброса, и текст про включение сбора не показывается", () => {
    const changed: Filters[] = [{ ...DEFAULT_FILTERS, partner: "p1" }, { ...DEFAULT_FILTERS, agent: "7" }, { ...DEFAULT_FILTERS, days: 7 }, { ...DEFAULT_FILTERS, test: true }];
    for (const f of changed) {
      expect(modeOf(nothing(), f), JSON.stringify(f)).toBe("nothing-found");
      const h = body(nothing(), f);
      expect(h).toContain(FOUND);
      expect(h).toContain("Сбросить фильтры");
      expect(h).not.toContain(FIRST);
    }
    expect(body(nothing(), { ...DEFAULT_FILTERS, partner: "p1" })).toContain("У «Студия «Лофт»» за 30 дней");
    expect(body(nothing(), { ...DEFAULT_FILTERS, test: true })).not.toContain("Тестовые не считаются");
    expect(body(nothing(), { ...DEFAULT_FILTERS, days: 7 })).toContain("Тестовые не считаются");
  });
});

describe("2б. выключатель сбора: выключен — события не пишутся и отчёту нечего показать", () => {
  const JOB = "J".repeat(22);
  const SID = "sidsidsid12345";
  const job = (o: Partial<JobInfo> = {}): JobInfo => ({ partnerId: "p1", isTest: false, staffId: 7, channel: "lk", status: "done", editKeyHash: null, open: true, ...o });
  let store: MemoryUsageStore;
  beforeEach(() => {
    store = new MemoryUsageStore();
    (globalThis as unknown as { __remlabUsage?: unknown }).__remlabUsage = store;
    store.jobs.set(JOB, job());
  });
  it("пусто, пробелы — выключено для всех; «all» — для всех; список — только названные компании", () => {
    for (const v of [undefined, "", "   "]) {
      expect(buyerTrackSwitch({ USAGE_BUYER_TRACK: v }), String(v)).toBe(false);
      expect(buyerTrackOn("p1", { USAGE_BUYER_TRACK: v })).toBe(false);
    }
    expect(buyerTrackOn("p1", { USAGE_BUYER_TRACK: "all" })).toBe(true);
    expect(buyerTrackOn(null, { USAGE_BUYER_TRACK: "all" })).toBe(true);
    expect(buyerTrackOn("p1", { USAGE_BUYER_TRACK: "p2, p1" })).toBe(true);
    expect(buyerTrackOn("p3", { USAGE_BUYER_TRACK: "p2,p1" })).toBe(false);
    expect(buyerTrackOn(null, { USAGE_BUYER_TRACK: "p2,p1" })).toBe(false);
    expect(buyerTrackSwitch({ USAGE_BUYER_TRACK: "p2" })).toBe(true);
  });
  it("выключено — recordBuyer молча пропускает и в журнал ничего не пишет; включено — пишет (значит, пустота при выключенном сборе — не «нет посетителей»)", async () => {
    const b = { job: JOB, sid: SID, ev: "open" } as never;
    expect(await recordBuyer(b, null, new Date("2026-12-30T10:00:00Z"), { USAGE_BUYER_TRACK: "" })).toBe("skipped");
    expect(await recordBuyer(b, null, new Date("2026-12-30T10:00:00Z"), {})).toBe("skipped");
    expect(store.rows).toHaveLength(0);
    expect(await recordBuyer(b, null, new Date("2026-12-30T10:00:00Z"), { USAGE_BUYER_TRACK: "all" })).toBe("written");
    expect(store.rows).toHaveLength(1);
  });
  it("включено, но для другой компании — тоже пропуск без записи (сбор по списку не «всем»)", async () => {
    const b = { job: JOB, sid: SID, ev: "open" } as never;
    expect(await recordBuyer(b, null, new Date("2026-12-30T10:00:00Z"), { USAGE_BUYER_TRACK: "p9" })).toBe("skipped");
    expect(store.rows).toHaveLength(0);
  });
});

describe("3. ошибка источника: 500 без сводки, не 200 с нулями", () => {
  const get = async (qs = "") => {
    const { GET } = await import("@/app/api/usage/admin/route");
    return GET(new Request(`https://remont-lab.online/api/usage/admin${qs}`));
  };
  beforeEach(() => { adminState.admin = true; adminState.boom = false; });

  it("источник упал — 500 {error:\"server\"}, не кэшируется, в теле нет сводки/таблицы и текста исключения; экран по такому ответу не нарисует «пусто»", async () => {
    adminState.boom = true;
    const res = await get("?from=2026-12-01&to=2026-12-30");
    expect(res.status).toBe(500);
    expect(res.headers.get("cache-control")).toMatch(/no-store/);
    const text = await res.text();
    expect(JSON.parse(text)).toEqual({ error: "server" });
    expect(text).not.toContain("summary");
    expect(text).not.toContain("ECONNREFUSED");
  });
  it("не вошедший в Админ — 404 (как «нет такой страницы»), плохой запрос — 400: это тоже не «пусто»", async () => {
    adminState.admin = false;
    expect((await get()).status).toBe(404);
    adminState.admin = true;
    const bad = await get("?agent=abc");
    expect(bad.status).toBe(400);
    expect(await bad.json()).toEqual({ error: "bad_agent" });
  });
  it("экран: ответ не 200 — это ошибка (throw), а не данные; ошибка без данных → блок «Не получилось загрузить» + «Повторить», до выбора пустого состояния; пустые состояния ошибку не показывают", () => {
    const src = readFileSync(path.join(process.cwd(), "components/usage/SsylkiView.tsx"), "utf8");
    expect(src).toMatch(/if \(!r\.ok\) throw new Error\(String\(r\.status\)\)/);
    expect(src).toMatch(/catch \{\s*if \(my === seq\.current\) setFailed\(true\);/);
    const iErr = src.indexOf("failed && !data ? (");
    const iLoad = src.indexOf(") : !data ? (");           // конец блока ошибки: дальше — «идёт загрузка», потом данные
    const iBody = src.indexOf("<SsylkiBody data={data}");
    expect(iErr).toBeGreaterThan(0);
    expect(iLoad).toBeGreaterThan(iErr);
    expect(iBody).toBeGreaterThan(iLoad);
    expect(src.slice(iErr, iLoad)).toContain(ERR);
    expect(src.slice(iErr, iLoad)).toContain("Повторить");
    for (const u of [nothing(), usage()]) expect(body(u)).not.toContain(ERR);
    expect(html(React.createElement(V.SsylkiView))).not.toContain(FIRST);   // пока идёт загрузка — ни «пусто», ни «ничего не нашлось»
    expect(html(React.createElement(V.SsylkiView))).not.toContain(FOUND);
  });
});

describe("4. три причины различимы по тексту и по виду", () => {
  it("«нет посещений» ≠ «сбор не включён» ≠ «ничего не нашлось»: три разных экрана, у каждого свой заголовок и ни одного чужого", () => {
    const visits0 = body(usage());
    const first = body(nothing());
    const found = body(nothing(), { ...DEFAULT_FILTERS, days: 7 });
    expect(new Set([visits0, first, found]).size).toBe(3);
    expect([visits0.includes(FIRST), first.includes(FIRST), found.includes(FIRST)]).toEqual([false, true, false]);
    expect([visits0.includes(FOUND), first.includes(FOUND), found.includes(FOUND)]).toEqual([false, false, true]);
    expect([visits0.includes("Ссылки покупателей"), first.includes("Ссылки покупателей"), found.includes("Ссылки покупателей")]).toEqual([true, false, false]);
  });
});
