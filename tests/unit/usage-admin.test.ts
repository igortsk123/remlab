import { describe, expect, it } from "vitest";
import { funnelOf, parseAdminParams, tableOf, visitsOf, TABLE_DEFAULT, TABLE_MAX, type LinkFact } from "@/lib/usage/admin-report";

// Z149 шаг 4: отчёт владельца «Ссылки покупателей» — чистая часть (без базы): параметры, воронка, таблица, хронология визитов. Запросы и ручка — usage-admin-db.test.ts.

const L = (id: string, o: Partial<LinkFact> = {}): LinkFact => ({
  id, partnerId: "p1", partnerName: "Компания", staffId: 1, channel: "lk", status: "done", isTest: false, createdAt: "2026-12-01T10:00:00.000Z", expiresAt: "2027-01-01T00:00:00.000Z",
  published: true, visits: 0, rooms: 0, views: 0, replaces: 0, shop: 0, copied: 0, activeSec: 0, lastVisitAt: null, ...o,
});
const q = (s: string) => new URLSearchParams(s);

describe("параметры запроса владельца", () => {
  it("по умолчанию: без тестовых, 100 строк; test=1 — с тестовыми; limit в границах 1…200", () => {
    expect(parseAdminParams(q(""))).toMatchObject({ test: false, limit: TABLE_DEFAULT, partner: null, agent: null, job: null });
    expect(parseAdminParams(q("test=1"))).toMatchObject({ test: true });
    expect(parseAdminParams(q("test=0"))).toMatchObject({ test: false });
    expect(parseAdminParams(q("limit=999"))).toMatchObject({ limit: TABLE_MAX });
    expect(parseAdminParams(q("limit=0"))).toMatchObject({ limit: 1 });
    expect(parseAdminParams(q("limit=7"))).toMatchObject({ limit: 7 });
  });
  it("мусор — отказ с названием поля, а не молчаливая подмена", () => {
    expect(parseAdminParams(q("partner=a b"))).toEqual({ error: "bad_partner" });
    expect(parseAdminParams(q("partner=" + "x".repeat(81)))).toEqual({ error: "bad_partner" });
    expect(parseAdminParams(q("agent=abc"))).toEqual({ error: "bad_agent" });
    expect(parseAdminParams(q("agent=-1"))).toEqual({ error: "bad_agent" });
    expect(parseAdminParams(q("test=yes"))).toEqual({ error: "bad_test" });
    expect(parseAdminParams(q("job=a/b"))).toEqual({ error: "bad_job" });
    expect(parseAdminParams(q("job=" + "j".repeat(65)))).toEqual({ error: "bad_job" });
    expect(parseAdminParams(q("limit=12x"))).toEqual({ error: "bad_limit" });
    expect(parseAdminParams(q("limit=1000"))).toEqual({ error: "bad_limit" });
  });
  it("нормальные значения проходят", () => {
    expect(parseAdminParams(q("partner=acme_1&agent=42&job=trial-abc_1&from=2026-12-01&to=2026-12-30"))).toMatchObject({ partner: "acme_1", agent: 42, job: "trial-abc_1", from: "2026-12-01", to: "2026-12-30" });
  });
});

describe("воронка", () => {
  it("ступени вложенные: каждая ссылка считается только если прошла все прежние; доли ≤ 100 %", () => {
    const links = [
      L("a"),                                                                                         // опубликована, никто не открыл
      L("b", { visits: 1 }),                                                                          // открыли, не смотрели
      L("c", { visits: 2, views: 3 }),                                                                // смотрели
      L("d", { visits: 1, views: 1, replaces: 1 }),                                                   // меняли мебель
      L("e", { visits: 1, views: 1, replaces: 1, shop: 2 }),                                          // дошли до магазина
      L("f", { visits: 1, views: 0, replaces: 4, shop: 4 }),                                          // замены без просмотра комнат: ступень «смотрели» не пройдена
      L("g", { published: false, visits: 3, views: 3, replaces: 1, shop: 1 }),                        // ссылку отозвали: не входит ни в одну ступень
      L("h", { visits: 0, views: 2, replaces: 1, shop: 1 }),                                          // события без «открыл» (потерялось): ступень «открыли» не пройдена — дальше не идёт
    ];
    const f = funnelOf(links);
    expect(f.map((s) => s.key)).toEqual(["published", "visited", "viewed", "replaced", "shop"]);
    expect(f.map((s) => s.n)).toEqual([7, 5, 3, 2, 1]);
    expect(f[0]).toMatchObject({ ofPrev: null, ofPublished: null });
    expect(f[1]).toMatchObject({ ofPrev: 71.4, ofPublished: 71.4 });
    expect(f[2]).toMatchObject({ ofPrev: 60, ofPublished: 42.9 });
    expect(f[3]).toMatchObject({ ofPrev: 66.7, ofPublished: 28.6 });
    expect(f[4]).toMatchObject({ ofPrev: 50, ofPublished: 14.3 });
    for (const s of f) if (s.ofPrev !== null) expect(s.ofPrev).toBeLessThanOrEqual(100);
  });
  it("«магазин» считается от «меняли мебель», а не от «смотрели»: ссылка с переходом в магазин без замен в магазин не входит", () => {
    const links = [
      L("a", { visits: 1, views: 1, replaces: 0, shop: 2 }),   // дошла до «смотрели», замен нет, а в магазин перешли: ступени «меняли мебель» и «магазин» — не пройдены
      L("b", { visits: 1, views: 1, replaces: 1, shop: 1 }),   // прошла всё
    ];
    const f = funnelOf(links);
    expect(f.map((s) => s.n)).toEqual([2, 2, 2, 1, 1]);
    expect(f[3]).toMatchObject({ ofPrev: 50, ofPublished: 50 });
    expect(f[4]).toMatchObject({ ofPrev: 100, ofPublished: 50 });   // от предыдущей ступени (1 из 1), не от «смотрели» (1 из 2)
  });
  it("пусто — нули и доли «нет данных» (null), без деления на ноль", () => {
    const f = funnelOf([]);
    expect(f.map((s) => s.n)).toEqual([0, 0, 0, 0, 0]);
    expect(f.slice(1).every((s) => s.ofPrev === null && s.ofPublished === null)).toBe(true);
  });
});

describe("таблица ссылок", () => {
  const names = new Map([["p1:1", "ivanov"]]);
  it("сверху — недавние визиты, ниже без визитов по дате создания; потолок строк и «ещё N»", () => {
    const links = [
      L("old-visit", { visits: 1, lastVisitAt: "2026-12-10T10:00:00.000Z", createdAt: "2026-11-01T00:00:00.000Z" }),
      L("new-visit", { visits: 1, lastVisitAt: "2026-12-20T10:00:00.000Z", createdAt: "2026-11-02T00:00:00.000Z" }),
      L("novisit-new", { createdAt: "2026-12-25T00:00:00.000Z" }),
      L("novisit-old", { createdAt: "2026-12-05T00:00:00.000Z" }),
    ];
    const all = tableOf(links, names, 100);
    expect(all.lines.map((x) => x.id)).toEqual(["new-visit", "old-visit", "novisit-new", "novisit-old"]);
    expect(all.more).toBe(0);
    const cut = tableOf(links, names, 3);
    expect(cut.lines).toHaveLength(3);
    expect(cut.more).toBe(1);
  });
  it("строка: компания, автор, повторные визиты, ссылка только у живой, «копировали» флагом, тест-пометка", () => {
    const [a, b] = tableOf([L("x", { visits: 3, copied: 2, isTest: true, partnerName: null, partnerId: null, staffId: null }), L("y", { published: false, staffId: 9 })], names, 10).lines;
    const x = a!.id === "x" ? a! : b!, y = a!.id === "y" ? a! : b!;
    expect(x).toMatchObject({ partner: "без компании", agent: "без автора", repeatVisits: 2, copied: true, test: true, link: "/try/x/tour" });
    expect(y).toMatchObject({ agent: "№9", link: null, copied: false, repeatVisits: 0 });
  });
  it("автор — подпись из списка, а не почта целиком", () => {
    const [r] = tableOf([L("z")], names, 10).lines;
    expect(r!.agent).toBe("ivanov");
  });
});

describe("карточка: хронология визитов", () => {
  const ev = (at: string, event: string, o: Record<string, unknown> = {}) => ({ at, event, sid: null, room_key: null, item_id: null, device: null, meta: {}, ...o }) as Parameters<typeof visitsOf>[0][number];
  it("визиты по sid, номер по первому открытию; sid наружу не уходит; события по времени; пульс — максимум", () => {
    const r = visitsOf([
      ev("2026-12-02T10:00:00Z", "tour.published", {}),
      ev("2026-12-02T10:05:00Z", "tour.link_copied", {}),
      ev("2026-12-03T09:00:00Z", "buyer.open", { sid: "SECRET-SID-AAAA", device: "mobile", meta: { lang: "ru" } }),
      ev("2026-12-03T09:00:10Z", "buyer.room_view", { sid: "SECRET-SID-AAAA", room_key: "kitchen" }),
      ev("2026-12-03T09:01:00Z", "product.replace", { sid: "SECRET-SID-AAAA", item_id: "sku-new", meta: { from: "sku-old" } }),
      ev("2026-12-03T09:02:00Z", "shop.click", { sid: "SECRET-SID-AAAA", item_id: "sku-new", meta: { host: "shop.example" } }),
      ev("2026-12-03T09:03:00Z", "buyer.pulse", { sid: "SECRET-SID-AAAA", meta: { activeSec: 120 } }),
      ev("2026-12-05T18:00:00Z", "buyer.open", { sid: "SECRET-SID-BBBB", device: "desktop" }),
      ev("2026-12-05T18:00:30Z", "buyer.photo_view", { sid: "SECRET-SID-BBBB", meta: { n: 3 } }),
    ]);
    expect(r.publishedAt).toBe("2026-12-02T10:00:00.000Z");
    expect(r.copied).toEqual(["2026-12-02T10:05:00.000Z"]);
    expect(r.visits.map((v) => [v.n, v.device, v.lang, v.activeSec, v.events.map((e) => e.kind)])).toEqual([
      [1, "mobile", "ru", 120, ["room", "replace", "shop"]], [2, "desktop", null, null, ["photo"]],
    ]);
    expect(r.visits[0]!.events[1]).toMatchObject({ itemId: "sku-new", from: "sku-old" });
    expect(r.visits[0]!.events[2]).toMatchObject({ host: "shop.example" });
    expect(r.visits[1]!.events[0]).toMatchObject({ n: 3 });
    expect(JSON.stringify(r)).not.toContain("SECRET-SID");
  });
  it("события без открытия (потерялось) идут в конец со своим номером; без sid — не визит", () => {
    const r = visitsOf([
      ev("2026-12-03T09:00:00Z", "buyer.room_view", { sid: "LOST-SID-0001", room_key: "hall" }),
      ev("2026-12-04T09:00:00Z", "buyer.open", { sid: "OPEN-SID-0001" }),
      ev("2026-12-04T09:00:05Z", "buyer.room_view", { room_key: "x" }),
    ]);
    expect(r.visits.map((v) => v.n)).toEqual([1, 2]);
    expect(r.visits[0]!.events).toHaveLength(0);
    expect(r.visits[1]!.events[0]).toMatchObject({ kind: "room", roomKey: "hall" });
  });
  it("отзыв и повторная публикация: берётся последнее", () => {
    const r = visitsOf([ev("2026-12-02T10:00:00Z", "tour.published"), ev("2026-12-03T10:00:00Z", "tour.revoked"), ev("2026-12-04T10:00:00Z", "tour.published")]);
    expect(r.publishedAt).toBe("2026-12-04T10:00:00.000Z");
    expect(r.revokedAt).toBe("2026-12-03T10:00:00.000Z");
  });
});
