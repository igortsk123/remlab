import { readFileSync, readdirSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { agentIn, buyerIn, buyerTrackOn, recordAgent, recordBuyer } from "@/lib/usage/buyer";
import { dedupOf, usageEvent, usageStats } from "@/lib/usage/emit";
import { AGENT_EV, BUYER_EV, EVENTS, MAX_ROWS_PER_VISIT, type UsageEventName } from "@/lib/usage/events";
import { purgeUsage } from "@/lib/usage/retention";
import { editKeyHash } from "@/lib/trial/edit-key";
import { MemoryUsageStore, type JobInfo } from "@/lib/usage/store";

// Z177, зона З: журнал событий использования на памяти процесса (Postgres — `usage-db.test.ts`). Без настоящих распознаваний.

const JOB = "J".repeat(22);
const OTHER = "O".repeat(22);
const SID = "sidsidsid12345";
const KEY = "K".repeat(22);
const T0 = new Date("2026-12-28T12:00:00Z");
const jobInfo = (o: Partial<JobInfo> = {}): JobInfo => ({ partnerId: "p1", isTest: false, staffId: 7, channel: "lk", status: "done", editKeyHash: null, open: true, ...o });
const ENV_ON = { USAGE_BUYER_TRACK: "all" };

let store: MemoryUsageStore;
beforeEach(() => {
  store = new MemoryUsageStore();
  (globalThis as unknown as { __remlabUsage?: unknown }).__remlabUsage = store;
  store.jobs.set(JOB, jobInfo());
  usageStats.failed = 0; usageStats.written = 0; usageStats.lastError = "";
});

const buy = (o: Record<string, unknown>, ua: string | null = null, at = T0, env: Record<string, string | undefined> = ENV_ON) =>
  recordBuyer(buyerIn.parse({ job: JOB, sid: SID, ev: "open", ...o }), ua, at, env);

describe("usageEvent", () => {
  it("пишет строку: компания, автор, канал и «тест» берутся из задания; день — в сводку", async () => {
    store.jobs.set(JOB, jobInfo({ isTest: true }));
    await usageEvent("tour.published", { jobId: JOB, detail: { by: "confirm" }, at: T0 });
    expect(store.rows).toHaveLength(1);
    expect(store.rows[0]).toMatchObject({ event: "tour.published", jobId: JOB, partnerId: "p1", staffId: 7, channel: "lk", isTest: true, meta: { by: "confirm" } });
    expect([...store.daily.values()]).toEqual([{ day: "2026-12-28", partnerId: "p1", staffId: 7, channel: "lk", event: "tour.published", isTest: true, n: 1 }]);
  });

  it("явные поля сильнее задания; день считается по Лондону", async () => {
    await usageEvent("intake.rejected", { partnerId: "p2", staffId: 3, channel: "api", why: "no_limit", at: new Date("2026-12-28T23:30:00Z") });
    await usageEvent("intake.rejected", { partnerId: "p2", staffId: 3, channel: "api", why: "no_limit", at: new Date("2026-06-28T23:30:00Z") });
    expect([...store.daily.values()].map((d) => d.day).sort()).toEqual(["2026-06-29", "2026-12-28"]);   // летом UTC+1 — уже следующий день
    expect(store.rows[0]).toMatchObject({ partnerId: "p2", staffId: 3, channel: "api", jobId: null });
  });

  it("не бросает: неизвестное имя и неверные поля считаются в failed, строки нет; лишние поля отсекаются", async () => {
    await expect(usageEvent("nope.nope")).resolves.toBeUndefined();
    await usageEvent("tour.published", { detail: { by: "someone" } });
    await usageEvent("login.success", { partnerId: "p1", detail: { password: "x", target_staff_id: 4 } });
    expect(usageStats.failed).toBe(2);
    expect(store.rows).toHaveLength(1);
    expect(store.rows[0]!.meta).toEqual({});   // target_staff_id у login.success не предусмотрен, пароль тем более
    store.put = async () => { throw new Error("boom"); };
    await expect(usageEvent("login.success", { partnerId: "p1" })).resolves.toBeUndefined();
    expect(usageStats.failed).toBe(3);
  });

  it("защита от дублей: открытие визита один раз, комната/товар — один раз на визит, переход в магазин — один раз на товар за визит (Z149-s3)", async () => {
    const f = { jobId: JOB, sid: SID, channel: "buyer" as const, partnerId: "p1", staffId: null };
    await usageEvent("buyer.open", { ...f, at: T0 }); await usageEvent("buyer.open", { ...f, at: T0 });
    await usageEvent("buyer.room_view", { ...f, roomKey: "kitchen", at: T0 }); await usageEvent("buyer.room_view", { ...f, roomKey: "kitchen", at: T0 });
    await usageEvent("buyer.room_view", { ...f, roomKey: "bed", at: T0 });
    const click = { ...f, itemId: "sku-1", detail: { host: "shop.example" } };
    await usageEvent("shop.click", { ...click, at: T0 }); await usageEvent("shop.click", { ...click, at: new Date(T0.getTime() + 20_000) });
    await usageEvent("shop.click", { ...click, at: new Date(T0.getTime() + 61_000) });
    expect(store.rows.map((r) => r.event)).toEqual(["buyer.open", "buyer.room_view", "buyer.room_view", "shop.click"]);
    expect([...store.daily.values()].find((d) => d.event === "shop.click")?.n).toBe(1);   // сводка = число записанных строк
    expect(dedupOf("login.success", {}, T0)).toBeNull();
    expect(dedupOf("render.ready", { dedup: "own" }, T0)).toBe("own");
  });

  it("пульс — одна строка на визит с наибольшими секундами, в дневную сводку не входит, потолок 3 часа", async () => {
    const f = { jobId: JOB, sid: SID, channel: "buyer" as const, partnerId: "p1", staffId: null };
    await usageEvent("buyer.pulse", { ...f, detail: { activeSec: 60 }, at: T0 });
    await usageEvent("buyer.pulse", { ...f, detail: { activeSec: 180 }, at: T0 });
    await usageEvent("buyer.pulse", { ...f, detail: { activeSec: 120 }, at: T0 });
    expect(store.rows).toHaveLength(1);
    expect(store.rows[0]!.meta.activeSec).toBe(180);
    expect(store.daily.size).toBe(0);
    expect(EVENTS["buyer.pulse"].safeParse({ activeSec: 99_999 }).success).toBe(false);
  });

  it("каждое событие имеет схему; нет полей про IP и User-Agent", () => {
    const text = readFileSync(path.join(process.cwd(), "lib/usage/events.ts"), "utf8") + readFileSync(path.join(process.cwd(), "db/init/097-usage.sql"), "utf8");
    expect(text).not.toMatch(/\b(ip|ip_addr|user_agent|ua)\b\s+(text|inet|varchar)/i);
    expect(Object.keys(EVENTS).length).toBeGreaterThan(20);
  });
});

describe("события покупателя", () => {
  it("выключатель: пусто — не пишем; all — пишем; список компаний — только своим", async () => {
    expect(await buy({}, null, T0, {})).toBe("skipped");
    expect(store.rows).toHaveLength(0);
    expect(await buy({}, null, T0, { USAGE_BUYER_TRACK: "p9, p1" })).toBe("written");
    expect(await buy({ ev: "view3d" }, null, T0, { USAGE_BUYER_TRACK: "p9" })).toBe("skipped");
    expect(buyerTrackOn(null, { USAGE_BUYER_TRACK: "p1" })).toBe(false);
    expect(buyerTrackOn(null, { USAGE_BUYER_TRACK: "all" })).toBe(true);
  });

  it("нет задания или тур закрыт (не готов, снят, не подтверждён) — молча, без записи", async () => {
    expect(await recordBuyer(buyerIn.parse({ job: OTHER, sid: SID, ev: "open" }), null, T0, ENV_ON)).toBe("skipped");
    store.jobs.set(JOB, jobInfo({ open: false }));
    expect(await buy({})).toBe("skipped");
    expect(store.rows).toHaveLength(0);
  });

  it("класс устройства из User-Agent; сам User-Agent, IP и имена в строке не хранятся", async () => {
    const ua = "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 Mobile/15E148";
    await buy({ lang: "en" }, ua);   // staff_id у строки покупателя = автор задания (чтобы срез «по агентам» видел визиты), сам покупатель анонимен
    const row = store.rows[0]!;
    expect(row).toMatchObject({ event: "buyer.open", device: "mobile", channel: "buyer", staffId: 7, partnerId: "p1", meta: { lang: "en" } });
    expect(JSON.stringify(row)).not.toContain("iPhone");
    expect(JSON.stringify(row)).not.toContain("Mozilla");
  });

  it("поля по событиям: комната, товар, домен магазина; без обязательного поля — пропуск", async () => {
    expect(await buy({ ev: "room" })).toBe("skipped");
    expect(await buy({ ev: "shop", item: "sku-1" })).toBe("skipped");      // нет домена
    expect(await buy({ ev: "product" })).toBe("skipped");                   // нет товара
    expect(await buy({ ev: "room", room: "kitchen" })).toBe("written");
    expect(await buy({ ev: "photo", room: "kitchen", n: 2 })).toBe("written");
    expect(await buy({ ev: "shop", item: "sku-1", host: "shop.example" })).toBe("written");
    expect(await buy({ ev: "replace", item: "sku-2", from: "sku-1" })).toBe("written");
    expect(store.rows.map((r) => [r.event, r.roomKey, r.itemId, r.meta])).toEqual([
      ["buyer.room_view", "kitchen", null, {}], ["buyer.photo_view", "kitchen", null, { n: 2 }],
      ["shop.click", null, "sku-1", { host: "shop.example" }], ["product.replace", null, "sku-2", { from: "sku-1" }],
    ]);
    expect(buyerIn.safeParse({ job: JOB, sid: SID, ev: "shop", item: "sku", host: "https://shop.example/x?y=1" }).success).toBe(false);   // адрес целиком не принимаем
    expect(buyerIn.safeParse({ job: JOB, sid: SID, ev: "hack" }).success).toBe(false);
  });

  it("активное время: не больше реально прошедшего с открытия (+запас) и не больше 3 часов", async () => {
    await buy({}, null, T0);
    await buy({ ev: "pulse", activeSec: 10_000 }, null, new Date(T0.getTime() + 60_000));
    expect(store.rows.find((r) => r.event === "buyer.pulse")!.meta.activeSec).toBe(150);   // 60 с + запас 90 с
    await buy({ ev: "pulse", activeSec: 140 }, null, new Date(T0.getTime() + 600_000));
    expect(store.rows.find((r) => r.event === "buyer.pulse")!.meta.activeSec).toBe(150);   // меньшее не затирает большее
  });

  it("потолок строк на визит: сверх — молча отбрасываем", async () => {
    for (let i = 0; i < MAX_ROWS_PER_VISIT + 20; i++) await buy({ ev: "product", item: `sku-${i}` });
    expect(store.rows).toHaveLength(MAX_ROWS_PER_VISIT);
    expect(await buy({ ev: "room", room: "late" })).toBe("skipped");
  });
});

describe("события агента", () => {
  it("ключ правки: чужой — 403, нет задания — 404, срок вышел — 410, свой — запись с автором из задания", async () => {
    store.jobs.set(JOB, jobInfo({ editKeyHash: editKeyHash(KEY) }));
    const a = (k: string, job = JOB) => recordAgent(agentIn.parse({ job, k, ev: "copied" }), T0);
    expect(await a("X".repeat(22))).toBe(403);
    expect(await a(KEY, OTHER)).toBe(404);
    expect(store.rows).toHaveLength(0);
    expect(await a(KEY)).toBe(204);
    expect(store.rows[0]).toMatchObject({ event: "tour.link_copied", staffId: 7, partnerId: "p1" });
    store.jobs.set(JOB, jobInfo({ editKeyHash: editKeyHash(KEY), status: "expired" }));
    expect(await a(KEY)).toBe(410);
  });
});

describe("срок хранения", () => {
  it("события старше 365 дней и сводка старше 730 уходят, свежее остаётся; сроки из env", async () => {
    const day = (d: number) => new Date(T0.getTime() - d * 86_400_000);
    await usageEvent("login.success", { partnerId: "p1", at: day(400) });
    await usageEvent("login.success", { partnerId: "p1", at: day(10) });
    await usageEvent("login.success", { partnerId: "p1", at: day(800) });
    const r = await purgeUsage(undefined, T0, {});
    expect(r).toEqual([{ kind: "usage_events", days: 365, deleted: 2 }, { kind: "usage_daily", days: 730, deleted: 1 }, { kind: "usage_actions", days: 90, deleted: 0 }]);
    expect(store.rows).toHaveLength(1);
    expect(store.daily.size).toBe(2);   // сводка за 400 и 10 дней назад осталась, за 800 — ушла
    expect((await purgeUsage(undefined, T0, { USAGE_EVENTS_DAYS: "5", USAGE_DAILY_DAYS: "bad" }))[0]).toEqual({ kind: "usage_events", days: 5, deleted: 1 });
  });

  it("Z149-s3: открытие товара, замена и переход в магазин — 90 дней; остальное по своим срокам", async () => {
    const day = (d: number) => new Date(T0.getTime() - d * 86_400_000);
    const f = { jobId: JOB, channel: "buyer" as const, partnerId: "p1", staffId: null };
    let n = 0;
    for (const [ev, d] of [["product.open", 100], ["product.open", 60], ["product.replace", 100], ["shop.click", 91], ["shop.click", 89], ["buyer.open", 100], ["buyer.pulse", 200]] as const) {
      await usageEvent(ev, { ...f, sid: `sid${++n}sidsid`, itemId: "sku-1", detail: ev === "shop.click" ? { host: "shop.example" } : ev === "buyer.pulse" ? { activeSec: 5 } : {}, at: day(d) });
    }
    const r = await purgeUsage(undefined, T0, {});
    expect(r.find((x) => x.kind === "usage_actions")).toEqual({ kind: "usage_actions", days: 90, deleted: 3 });
    expect(store.rows.map((x) => `${x.event}`).sort()).toEqual(["buyer.open", "buyer.pulse", "product.open", "shop.click"]);   // остались: открытие визита и пульс (365 дн.), свежие действия
    expect(r.find((x) => x.kind === "usage_events")!.deleted).toBe(0);
    const custom = await purgeUsage(undefined, T0, { USAGE_ACTIONS_DAYS: "30", USAGE_EVENTS_DAYS: "20" });
    expect(custom.find((x) => x.kind === "usage_actions")!.days).toBe(20);   // срок действий не длиннее общего
  });
});

describe("Z149-s3: действия покупателя в туре", () => {
  it("замена — один раз на пару «было → стало»; новая пара и новая вкладка — новые строки; открытие товара — один раз на визит", async () => {
    await buy({ ev: "replace", item: "p1:b", from: "p1:a" });
    await buy({ ev: "replace", item: "p1:b", from: "p1:a" }, null, new Date(T0.getTime() + 300_000));
    await buy({ ev: "replace", item: "p1:a", from: "p1:b" }, null, new Date(T0.getTime() + 400_000));
    await buy({ ev: "replace", item: "p1:b" });                                             // без «было» — своя строка
    await buy({ ev: "product", item: "p1:b" }); await buy({ ev: "product", item: "p1:b" });
    await buy({ ev: "shop", item: "p1:b", host: "shop.example" }); await buy({ ev: "shop", item: "p1:b", host: "shop.example" }, null, new Date(T0.getTime() + 900_000));
    expect(store.rows.map((r) => `${r.event}:${r.itemId}:${(r.meta as { from?: string }).from ?? ""}`)).toEqual([
      "product.replace:p1:b:p1:a", "product.replace:p1:a:p1:b", "product.replace:p1:b:", "product.open:p1:b:", "shop.click:p1:b:"]);
    await buy({ ev: "shop", item: "p1:b", host: "shop.example", sid: "othersid12345" });       // другой визит — отдельный «раз»
    expect(store.rows.filter((r) => r.event === "shop.click")).toHaveLength(2);
  });

  it("без IP: ни в схеме приёма, ни в маяке, ни в таблице событий; лишнее поле приём отсекает", () => {
    const sql = readFileSync(path.join(process.cwd(), "db/init/097-usage.sql"), "utf8").split("\n").filter((l) => !l.trim().startsWith("--")).join("\n");
    expect(sql).not.toMatch(/\bip\b/i);
    expect(buyerIn.parse({ job: JOB, sid: SID, ev: "shop", item: "x", host: "a.example", ip: "1.2.3.4", ua: "x" })).not.toHaveProperty("ip");
    const code = readFileSync(path.join(process.cwd(), "components/usage/beacon.js"), "utf8").replace(/\/\*[\s\S]*?\*\//g, "").replace(/^\s*\/\/.*$/gm, "");   // без комментариев
    expect(code).not.toMatch(/forwarded|\bip\b|remoteAddr/i);
  });

  it("разметка тура: каждая ссылка «В магазин» несёт метку товара; открытие и замена зовут маяк через общую функцию", () => {
    const html = readFileSync(path.join(process.cwd(), "tools/scout/flat215-demo/index.html"), "utf8");
    const links = [...html.matchAll(/<a [^>]*>В магазин<\/a>/g)].map((m) => m[0]);
    expect(links.length).toBeGreaterThanOrEqual(4);
    for (const l of links) expect(l, l).toMatch(/usgDi\(|data-item=/);
    expect(html).toMatch(/function usg\(k,a,b\)\{try\{const u=window\.RemlabUsage;/);
    expect(html).toMatch(/if\(IC\.p&&IC\.p\.uid\)usg\('product',IC\.p\.uid\)/);
    expect(html).toMatch(/if\(now&&now!==was\)usg\('replace',now,was\|\|undefined\)/);
    expect(html).not.toMatch(/RemlabUsage\.(init|copied|editor)/);   // страница тура не управляет маяком, только шлёт события
  });
});

describe("маяк beacon.js (в песочнице без браузера)", () => {
  type Sent = { url: string; body: Record<string, unknown> };
  type Api = { init: (o: unknown) => void; room: (k: string) => void; copied: () => void };
  const run = (opts: Record<string, unknown>, session: Record<string, string> = {}) => {
    const sent: Sent[] = [];
    const listeners: Record<string, ((e: unknown) => void)[]> = {};
    const timers: (() => void)[] = [];
    const doc = { documentElement: { lang: "en" }, visibilityState: "visible", addEventListener: (t: string, f: (e: unknown) => void) => { (listeners[t] ??= []).push(f); } };
    const w: Record<string, unknown> = {
      document: doc, location: { href: "https://tour.example/try/abc/tour" }, crypto: { getRandomValues: (b: Uint8Array) => b.fill(7) },
      sessionStorage: { getItem: (k: string) => session[k] ?? null, setItem: (k: string, v: string) => { session[k] = v; } },
      navigator: { sendBeacon: (url: string, blob: Blob) => { sent.push({ url, body: JSON.parse((blob as unknown as { _t: string })._t) }); return true; } },
      addEventListener: (t: string, f: (e: unknown) => void) => { (listeners[t] ??= []).push(f); }, setInterval: (f: () => void) => { timers.push(f); return 1; },
    };
    const ctx = vm.createContext({ ...w, window: w, Date, Blob: class { _t: string; constructor(p: string[]) { this._t = p.join(""); } }, URL });
    vm.runInContext(readFileSync(path.join(process.cwd(), "components/usage/beacon.js"), "utf8"), ctx);
    const api = ((w as { RemlabUsage?: Api }).RemlabUsage ?? (ctx as { RemlabUsage: Api }).RemlabUsage);
    api.init(opts);
    return { sent, api, listeners, timers, session };
  };

  it("покупатель: «открыл» с языком, пульс по таймеру, клик по товару — только домен магазина", () => {
    const r = run({ job: JOB });
    expect(r.sent[0]).toMatchObject({ url: "/api/usage/buyer", body: { job: JOB, ev: "open", lang: "en" } });
    expect(String(r.sent[0]!.body.sid)).toMatch(/^[A-Za-z0-9_-]{8,24}$/);
    expect(r.session.rlu_sid).toBe(r.sent[0]!.body.sid);
    r.timers[0]!();
    expect(r.sent[1]!.body).toMatchObject({ ev: "pulse" });
    const a = { getAttribute: (n: string) => ({ "data-item": "sku-9", href: "https://Shop.Example/p/1?utm=secret" })[n] ?? null };
    r.listeners.click![0]!({ target: { closest: () => a } });
    expect(r.sent.at(-1)!.body).toMatchObject({ ev: "shop", item: "sku-9", host: "shop.example" });
    expect(JSON.stringify(r.sent)).not.toContain("secret");
    r.api.room("kitchen");
    expect(r.sent.at(-1)!.body).toMatchObject({ ev: "room", room: "kitchen" });
  });

  describe("активные секунды и перезагрузка страницы (Z149-s1, замечание a15 п. 1)", () => {
    afterEach(() => { vi.useRealTimers(); });
    const at = (sec: number) => vi.setSystemTime(new Date(T0.getTime() + sec * 1000));

    it("накопленное время хранится в sessionStorage и продолжается после перезагрузки (та же вкладка)", () => {
      vi.useFakeTimers({ toFake: ["Date"] });
      at(0);
      const session: Record<string, string> = {};
      const a = run({ job: JOB }, session);
      at(42);
      a.timers[0]!();
      expect(a.sent.at(-1)!.body).toMatchObject({ ev: "pulse", activeSec: 42 });
      expect(session.rlu_act).toBe("42");
      at(50);                                   // страница перезагрузилась: новая страница, та же вкладка (тот же session)
      const b = run({ job: JOB }, session);
      at(60);
      b.timers[0]!();
      expect(b.sent.at(-1)!.body).toMatchObject({ ev: "pulse", activeSec: 52 });   // 42 прежних + 10 новых
    });

    it("новая вкладка и мусор в хранилище — счёт с нуля", () => {
      vi.useFakeTimers({ toFake: ["Date"] });
      for (const bad of [undefined, "", "abc", "-5", "999999"]) {
        at(0);
        const c = run({ job: JOB }, bad === undefined ? {} : { rlu_sid: "abcdefgh12345", rlu_act: bad });
        c.timers[0]!();
        expect(c.sent.at(-1)!.body).toMatchObject({ ev: "pulse", activeSec: 0 });
      }
    });
  });

  it("просмотр агентом или владельцем (preview) и неверный номер задания — ничего не шлёт", () => {
    expect(run({ job: JOB, preview: true }).sent).toEqual([]);
    expect(run({ job: "bad" }).sent).toEqual([]);
    const p = run({ job: JOB, preview: true }); p.api.room("x");
    expect(p.sent).toEqual([]);
  });

  it("агент: «ссылка скопирована» уходит на ручку агента с ключом; покупательских событий нет", () => {
    const r = run({ job: JOB, k: KEY, agent: true });
    expect(r.sent).toEqual([]);
    r.api.copied();
    expect(r.sent).toEqual([{ url: "/api/usage/agent", body: { job: JOB, k: KEY, ev: "copied" } }]);
  });
});

// О6 · 076 плана Астры: словарь событий зафиксирован — у каждого события есть назначение и известно, кто его пишет.
// Новое событие в `EVENTS` без строки здесь, строка про несуществующее событие, лишнее имя в вызове `usageEvent`/`accessEvent` — тест красный.
type Writer = { how: "usageEvent"; file: string } | { how: "BUYER_EV" | "AGENT_EV" } | { how: "audit"; file: string; marker: string } | { how: "нет" };
const DICT: Record<UsageEventName, { group: string; why: string; by: Writer }> = {
  "tour.published": { group: "агент", why: "тур стал доступен покупателю по ссылке: подтверждение или готовность", by: { how: "usageEvent", file: "lib/trial/agent-events.ts" } },
  "tour.link_copied": { group: "агент", why: "менеджер скопировал ссылку для покупателя", by: { how: "AGENT_EV" } },
  "tour.revoked": { group: "агент", why: "ссылка снята партнёром или истекла; отчёт читает «опубликован = есть published и нет более позднего revoked»", by: { how: "нет" } },
  "agent.open_editor": { group: "агент", why: "менеджер открыл редактор тура", by: { how: "AGENT_EV" } },
  "edit.saved": { group: "агент", why: "правка тура сохранена, число комнат", by: { how: "нет" } },
  "buyer.open": { group: "покупатель", why: "открыл тур, начало визита, язык страницы", by: { how: "BUYER_EV" } },
  "buyer.pulse": { group: "покупатель", why: "активные секунды визита, одна строка на визит", by: { how: "BUYER_EV" } },
  "buyer.room_view": { group: "покупатель", why: "смотрел комнату, один раз на комнату за визит", by: { how: "BUYER_EV" } },
  "buyer.view_3d": { group: "покупатель", why: "включил 3D-вид", by: { how: "BUYER_EV" } },
  "buyer.photo_view": { group: "покупатель", why: "открыл фото по кнопке", by: { how: "BUYER_EV" } },
  "product.open": { group: "покупатель", why: "открыл карточку товара", by: { how: "BUYER_EV" } },
  "product.replace": { group: "покупатель", why: "заменил товар на другой", by: { how: "BUYER_EV" } },
  "shop.click": { group: "покупатель", why: "перешёл в магазин, только домен; из этих строк считается комиссия", by: { how: "BUYER_EV" } },
  "login.success": { group: "доступ", why: "успешный вход сотрудника компании", by: { how: "audit", file: "lib/lk/company.ts", marker: "login.success" } },
  "staff.created": { group: "доступ", why: "добавлен сотрудник; в журнал пишется как lk.staff.add", by: { how: "audit", file: "lib/lk/company.ts", marker: "lk.staff.add" } },
  "staff.changed": { group: "доступ", why: "права или данные сотрудника изменены; в журнал пишется как lk.staff.change", by: { how: "audit", file: "lib/lk/company.ts", marker: "lk.staff.change" } },
  "staff.disabled": { group: "доступ", why: "сотрудник отключён", by: { how: "нет" } },
  "api_key.created": { group: "доступ", why: "выпущен ключ доступа", by: { how: "audit", file: "lib/lk/keys.ts", marker: "api_key.created" } },
  "api_key.revoked": { group: "доступ", why: "ключ отозван", by: { how: "audit", file: "lib/lk/keys.ts", marker: "api_key.revoked" } },
  "perm_code.revoked": { group: "доступ", why: "постоянный код отозван", by: { how: "audit", file: "lib/access/staff.ts", marker: "perm_code.revoked" } },
  "intake.rejected": { group: "приём", why: "заявка отклонена до создания задания; причина — короткий код", by: { how: "usageEvent", file: "lib/partner-api/prinyat.ts" } },
  "render.queued": { group: "фото", why: "фото поставлено в очередь", by: { how: "usageEvent", file: "lib/trial/foto-actual.ts" } },
  "render.started": { group: "фото", why: "фото взято в работу", by: { how: "usageEvent", file: "lib/trial/foto-actual.ts" } },
  "render.ready": { group: "фото", why: "фото готово", by: { how: "usageEvent", file: "lib/trial/foto-actual.ts" } },
  "render.invalidated": { group: "фото", why: "готовое фото устарело после правки тура", by: { how: "usageEvent", file: "lib/trial/foto-actual.ts" } },
  "render.failed": { group: "фото", why: "фото не получилось, причина в detail", by: { how: "usageEvent", file: "lib/trial/foto-actual.ts" } },
  "rebuild.started": { group: "агент", why: "пересборка тура взята в работу, вид и номер попытки", by: { how: "нет" } },
  "rebuild.done": { group: "агент", why: "пересборка тура закончена, новая версия и причина", by: { how: "нет" } },
  "rebuild.failed": { group: "агент", why: "пересборка тура не удалась, причина — короткий код", by: { how: "нет" } },
};
const GROUPS = new Set(["агент", "покупатель", "доступ", "приём", "фото"]);
const sourceFiles = (dir: string): string[] =>
  readdirSync(path.join(process.cwd(), dir), { withFileTypes: true }).flatMap((d) => {
    const rel = `${dir}/${d.name}`;
    if (d.isDirectory()) return d.name === "node_modules" || d.name === ".next" ? [] : sourceFiles(rel);
    return /\.tsx?$/.test(d.name) ? [rel] : [];
  });
const readSrc = (rel: string) => readFileSync(path.join(process.cwd(), rel), "utf8");
const CALL = /(?:usageEvent|accessEvent)\(\s*["']([a-z_.0-9]+)["']/g;

describe("словарь событий: у каждого — назначение и известный пишущий", () => {
  it("строки словаря и `EVENTS` совпадают имя в имя; группа из пяти известных, назначение — настоящая фраза", () => {
    expect(Object.keys(DICT).sort()).toEqual(Object.keys(EVENTS).sort());
    for (const [name, d] of Object.entries(DICT)) {
      expect(GROUPS.has(d.group), name).toBe(true);
      expect(d.why.trim().split(/\s+/).length, name).toBeGreaterThanOrEqual(2);
    }
  });

  it("кто пишет: файл содержит имя события; через маяк — событие есть в `BUYER_EV`/`AGENT_EV`; «нет» — никто не вызывает запись с этим именем", () => {
    const files = [...sourceFiles("lib"), ...sourceFiles("app")].filter((f) => f !== "lib/usage/events.ts");
    for (const [name, d] of Object.entries(DICT)) {
      const by = d.by;
      if (by.how === "usageEvent") expect(readSrc(by.file), `${name} ← ${by.file}`).toContain(`"${name}"`);
      else if (by.how === "audit") expect(readSrc(by.file), `${name} ← ${by.file}`).toContain(by.marker);
      else if (by.how === "BUYER_EV") expect(Object.values(BUYER_EV), name).toContain(name);
      else if (by.how === "AGENT_EV") expect(Object.values(AGENT_EV), name).toContain(name);
      else {
        const callers = files.filter((f) => [...readSrc(f).matchAll(CALL)].some((m) => m[1] === name));
        expect(callers, `${name}: запись подключили — поменяйте строку словаря`).toEqual([]);
      }
    }
  });

  it("в коде нет вызова `usageEvent`/`accessEvent` с именем вне словаря (кроме старого синонима `job.rejected`)", () => {
    const known = new Set<string>([...Object.keys(EVENTS), "job.rejected", "login.success", "api_key.created", "api_key.revoked", "perm_code.revoked"]);
    const found: string[] = [];
    for (const f of [...sourceFiles("lib"), ...sourceFiles("app")]) {
      if (f === "lib/usage/events.ts") continue;
      for (const m of readSrc(f).matchAll(CALL)) if (!known.has(m[1]!)) found.push(`${f}: ${m[1]}`);
    }
    expect(found).toEqual([]);
  });

  it("ключи маяка ведут только на события словаря", () => {
    for (const n of [...Object.values(BUYER_EV), ...Object.values(AGENT_EV)]) expect(Object.hasOwn(EVENTS, n), n).toBe(true);
  });
});
