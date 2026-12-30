import { readFileSync } from "node:fs";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import { ADMIN_ITEMS } from "@/components/lk/menu";
import { forStaff, type AdminUsage, type LinkCard, type LinkLine } from "@/lib/usage/admin-report";
import { DEFAULT_FILTERS, canShowMore, chipsOf, deviceTile, eventLine, fmtSec, footOf, modeOf, queryOf, tilesOf, type Filters } from "@/lib/usage/admin-view";

// Z149-s5 «Админ → Ссылки покупателей» (макет d1, ответ Astra 30.12 п.3): сотруднику — сводка, фильтры, таблица; подробная история визитов — только владельцу; IP нигде нет.
(globalThis as { React?: unknown }).React = React;
const html = (el: React.ReactElement): string => renderToStaticMarkup(el);
const V = await import("@/components/usage/SsylkiView");
const C = await import("@/components/usage/SsylkaCardView");

const line = (o: Partial<LinkLine> = {}): LinkLine => ({
  id: "kq7f2m00-0000-4000-8000-000000000001", partner: "Студия «Лофт»", partnerId: "p1", agent: "anna.k", channel: "Кабинет", createdAt: "2026-12-28T10:12:00Z", expiresAt: null, published: true, test: false,
  visits: 5, repeatVisits: 4, activeSec: 370, rooms: 4, replaces: 2, shop: 3, copied: true, lastVisitAt: "2026-12-29T14:20:00Z", link: null, ...o,
} as LinkLine);
const usage = (o: Partial<AdminUsage> = {}): AdminUsage => ({
  ok: true, window: { from: "2026-12-01", to: "2026-12-30" }, caption: "Считаем ссылки и визиты, а не людей. Переход в магазин — не покупка.", test: false, partner: null,
  summary: { created: 48, done: 48, failed: 0, published: 48, refunded: 0, withVisit: 31, withShop: 6, visits: 74, repeatVisits: 43, rooms: 9, medianActiveSec: 220, efficiency: { published: 100, visited: 65, shop: 13 }, fewData: false, links: 48 },
  devices: { mobile: 45, tablet: 5, desktop: 24, unknown: 0 },
  funnel: [{ key: "published", n: 48, ofPrev: null, ofPublished: null }, { key: "visited", n: 31, ofPrev: 65, ofPublished: 65 }, { key: "viewed", n: 27, ofPrev: 87, ofPublished: 56 }, { key: "replaced", n: 9, ofPrev: 33, ofPublished: 19 }, { key: "shop", n: 6, ofPrev: 67, ofPublished: 13 }],
  days: Array.from({ length: 14 }, (_, i) => ({ day: `2026-12-${String(17 + i).padStart(2, "0")}`, created: 1, visits: i })),
  partnerOptions: [{ id: "p1", name: "Студия «Лофт»" }], agentOptions: [{ id: 7, label: "anna.k" }],
  table: [line(), line({ id: "w5hn1r00-0000-4000-8000-000000000002", visits: 0, repeatVisits: 0, activeSec: 0, lastVisitAt: null, copied: false, test: true })], tableMore: 0,
  limits: { table: 100, links: 5000, visits: 20000 }, truncated: { links: false, visits: false }, ...o,
} as unknown as AdminUsage);
const body = (u: AdminUsage, f: Filters = DEFAULT_FILTERS): string => html(React.createElement(V.SsylkiBody, { data: u, f, set: () => {}, reset: () => {}, more: () => {} }));

const card = (o: Partial<LinkCard> = {}): LinkCard => ({
  ok: true, id: "kq7f2m00-0000-4000-8000-000000000001", partner: { id: "p1", name: "Студия «Лофт»" }, agent: "anna.k", channel: "Кабинет", status: "published", test: false, createdAt: "2026-12-28T10:00:00Z",
  expiresAt: "2027-12-28T10:00:00Z", published: true, publishedAt: "2026-12-28T10:12:00Z", revokedAt: null, copiedAt: ["2026-12-29T09:40:00Z"], copiedMore: 0,
  visits: [{ n: 1, at: "2026-12-28T10:20:00Z", device: "mobile", lang: "ru", activeSec: 70, events: [{ at: "2026-12-28T10:21:00Z", kind: "room", roomKey: "living" }, { at: "2026-12-28T10:22:00Z", kind: "shop", host: "hoff.ru" }] },
    { n: 2, at: "2026-12-29T14:20:00Z", device: "desktop", lang: "ru", activeSec: 150, events: [] }], visitsMore: 0, truncated: false, caption: "", visitsTotal: 2, copiedTotal: 1, ...o,
} as LinkCard);

describe("Z149-s5: чистые функции показа", () => {
  it("запрос: агент только внутри компании, лишнее не шлём", () => {
    const now = new Date("2026-12-30T10:00:00Z");
    expect(queryOf(DEFAULT_FILTERS, now)).toBe("from=2026-12-01&to=2026-12-30");
    expect(queryOf({ ...DEFAULT_FILTERS, agent: "7" }, now)).not.toContain("agent");
    expect(queryOf({ ...DEFAULT_FILTERS, partner: "p1", agent: "7", test: true, limit: 200, days: 7 }, now)).toBe("partner=p1&agent=7&from=2026-12-24&to=2026-12-30&test=1&limit=200");
  });
  it("чипы — только то, что отличается от начального; «×» у каждого", () => {
    expect(chipsOf(DEFAULT_FILTERS, null, null)).toEqual([]);
    expect(chipsOf({ ...DEFAULT_FILTERS, partner: "p1", days: 7, test: true }, "Лофт", null).map((c) => c.key)).toEqual(["partner", "days", "test"]);
  });
  it("числа: время «мин с», устройства долями, визитов больше потолка — «+»", () => {
    expect(fmtSec(220)).toBe("3 мин 40 с");
    expect(fmtSec(null)).toBe("—");
    expect(deviceTile({ mobile: 61, desktop: 32, tablet: 7, unknown: 3 })).toBe("61 · 32 · 7");
    expect(deviceTile({ mobile: 0, desktop: 0, tablet: 0, unknown: 2 })).toBe("—");
    expect(tilesOf(usage({ truncated: { links: false, visits: true } }))[0]!.value).toBe("74+");
    expect(tilesOf(usage()).map((t) => t.label)).toEqual(["Визитов", "Повторных визитов", "Активное время, медиана", "Телефон · ПК · планшет, %"]);
  });
  it("состояния: пусто впервые / ничего не нашлось / данные", () => {
    const none = usage({ table: [], summary: { ...usage().summary, links: 0 } });
    expect(modeOf(none, DEFAULT_FILTERS)).toBe("first-empty");
    expect(modeOf(none, { ...DEFAULT_FILTERS, partner: "p1" })).toBe("nothing-found");
    expect(modeOf(usage(), DEFAULT_FILTERS)).toBe("data");
  });
  it("подвал таблицы и «Показать 200»", () => {
    expect(footOf(usage())).toContain("Показаны все 2");
    const more = usage({ tableMore: 1140 });
    expect(footOf(more)).toContain("Показаны 2 из 1 142");
    expect(canShowMore(more, DEFAULT_FILTERS)).toBe(true);
    expect(canShowMore(more, { ...DEFAULT_FILTERS, limit: 200 })).toBe(false);
    expect(canShowMore(usage(), DEFAULT_FILTERS)).toBe(false);
  });
  it("лента: товар — номер (названия в контракте нет), магазин — домен", () => {
    expect(eventLine({ at: "2026-12-28T10:22:00Z", kind: "shop", host: "hoff.ru" })).toMatchObject({ what: "Ушёл в магазин", detail: "hoff.ru" });
    expect(eventLine({ at: "2026-12-28T10:22:00Z", kind: "replace", from: "11", itemId: "22" }).detail).toBe("№ 11 → № 22");
  });
});

describe("Z149-s5: экран на готовой разметке (состояния макета)", () => {
  it("сводка: плитки, воронка с двумя процентами текстом, дни, таблица со ссылкой на карточку", () => {
    const h = body(usage());
    for (const w of ["Визитов", "Воронка", "Визиты по дням", "Опубликовано", "Ушли в магазин", "65 % · 65 %", "Ссылки покупателей", "/admin/ssylki-pokupatelej/kq7f2m00-0000-4000-8000-000000000001"]) expect(h).toContain(w);
    expect(h).not.toMatch(/Данных пока мало|Визитов больше/);
  });
  it("мало данных и больше потолка — плашки; воронка серая", () => {
    expect(body(usage({ summary: { ...usage().summary, fewData: true } }))).toContain("Данных пока мало");
    expect(body(usage({ truncated: { links: false, visits: true } }))).toContain("Визитов больше 20 000");
  });
  it("пусто впервые и «ничего не нашлось»", () => {
    const none = usage({ table: [], summary: { ...usage().summary, links: 0 } });
    expect(body(none)).toContain("Здесь появятся визиты покупателей");
    expect(body(none, { ...DEFAULT_FILTERS, partner: "p1", days: 7 })).toMatch(/Ничего не нашлось[\s\S]*Студия «Лофт»[\s\S]*Сбросить фильтры/);
  });
  it("тестовая ссылка помечена только при «Считать тестовые»; IP и сессии на экране нет", () => {
    expect(body(usage())).not.toContain(">тест<");
    const h = body(usage(), { ...DEFAULT_FILTERS, test: true });
    expect(h).toContain("тест");
    expect(h).not.toMatch(/\bip\b|ip_hash|sid/i);
  });
  it("фильтры: агент недоступен без компании; чип «×» и «Сбросить»", () => {
    const f = (fl: Filters) => html(React.createElement(V.Filters_, { data: usage(), f: fl, set: () => {}, reset: () => {}, count: "48 ссылок" }));
    expect(f(DEFAULT_FILTERS)).toMatch(/disabled/);
    const h = f({ ...DEFAULT_FILTERS, partner: "p1", test: true });
    expect(h).toContain("Убрать фильтр Студия «Лофт»");
    expect(h).toContain("Сбросить");
  });
});

describe("Z149-s5: история визитов — только владельцу (на сервере, не прятанием)", () => {
  it("forStaff вырезает визиты и копирования, числа оставляет, помечает visitsHidden", () => {
    const s = forStaff(card());
    expect(s.visits).toEqual([]);
    expect(s.copiedAt).toEqual([]);
    expect(s.visitsHidden).toBe(true);
    expect(s.visitsTotal).toBe(2);
    expect(s.copiedTotal).toBe(1);
    expect(JSON.stringify(s)).not.toContain("hoff.ru");
  });
  it("ручка: владелец получает полную карточку, остальные — forStaff", () => {
    const src = readFileSync("app/api/usage/admin/route.ts", "utf8");
    expect(src).toContain("isOwnerRequest(req) ? card : forStaff(card)");
  });
  it("карточка владельца: лента визитов, новые сверху; сотрудника — строка про владельца, без ленты", () => {
    const own = html(React.createElement(C.CardBody, { c: card() }));
    expect(own).toContain("hoff.ru");
    expect(own.indexOf("Визит 2")).toBeLessThan(own.indexOf("Визит 1"));
    const staff = html(React.createElement(C.CardBody, { c: forStaff(card()) }));
    expect(staff).toContain("видит только владелец");
    expect(staff).not.toContain("hoff.ru");
    expect(staff).not.toContain("Визит 1");
  });
  it("карточка: снятая ссылка — «Снята»; без визитов — «ещё не заходили»", () => {
    expect(html(React.createElement(C.CardBody, { c: card({ status: "revoked", revokedAt: "2026-12-29T18:05:00Z" }) }))).toContain("Снята");
    expect(html(React.createElement(C.CardBody, { c: card({ visits: [], visitsTotal: 0, copiedAt: [], copiedTotal: 0 }) }))).toContain("ещё не заходили");
  });
});

describe("Z149-s5: меню", () => {
  it("«Ссылки покупателей» — сразу после «Журнала просмотров», ничего не убрано", () => {
    const labels = ADMIN_ITEMS.map((i) => i.label);
    expect(labels.indexOf("Ссылки покупателей")).toBe(labels.indexOf("Журнал просмотров") + 1);
    expect(ADMIN_ITEMS.find((i) => i.label === "Ссылки покупателей")!.href).toBe("/admin/ssylki-pokupatelej");
  });
});
