import { promises as fs, readFileSync } from "node:fs";
import path from "node:path";
import vm from "node:vm";
import { afterAll, beforeAll, beforeEach, describe, expect, it } from "vitest";
import type postgresT from "postgres";
import { TRIAL_DB_LOCK_WAIT_MS, lockTrialDb, type TrialDbLock } from "./_trial-db-lock";
import { haveJobCols } from "./_usage-cols";
import { buyerIn, recordBuyer } from "@/lib/usage/buyer";
import { usageEvent, usageStats } from "@/lib/usage/emit";
import { EVENTS } from "@/lib/usage/events";
import { MemoryUsageStore, type JobInfo } from "@/lib/usage/store";

// Z4281 (план Астры № 3, карточка 6.9): события «открыл товар / заменил / ушёл в магазин» несут постоянный номер товара (`itemId` — общее поле строки, а не второе поле в событии).
// Открытие — один раз на реальное открытие (перерисовка не удваивает), автозамена и действия сотрудников не идут в покупательские показатели, событие без номера товара
// по-прежнему принимается. Без базы — журнал на памяти процесса; с `TEST_DATABASE_URL` — то же на настоящей пустой Postgres + расчёт «заменили на этот / заменили этот».

const JOB = "J".repeat(22);
const SID = "sidsidsid12345";
const T0 = new Date("2026-12-28T12:00:00Z");
const min = (n: number) => new Date(T0.getTime() + n * 60_000);
const jobInfo = (o: Partial<JobInfo> = {}): JobInfo => ({ partnerId: "p1", isTest: false, staffId: 7, channel: "lk", status: "done", editKeyHash: null, open: true, ...o });
const ENV_ON = { USAGE_BUYER_TRACK: "all" };

describe("событие с товаром — журнал на памяти", () => {
  let store: MemoryUsageStore;
  beforeEach(() => {
    store = new MemoryUsageStore();
    (globalThis as unknown as { __remlabUsage?: unknown }).__remlabUsage = store;
    store.jobs.set(JOB, jobInfo());
    usageStats.failed = 0; usageStats.written = 0; usageStats.lastError = "";
  });
  const buy = (o: Record<string, unknown>, at = T0) => recordBuyer(buyerIn.parse({ job: JOB, sid: SID, ev: "open", ...o }), null, at, ENV_ON);
  const rowsOf = () => store.rows.map((r) => [r.event, r.itemId, r.roomKey, r.meta]);

  it("три события несут номер товара: открыл (с комнатой), заменил (новый — itemId, прежний — from), ушёл в магазин (с доменом)", async () => {
    expect(await buy({ ev: "product", item: "sku-a", room: "kitchen" })).toBe("written");
    expect(await buy({ ev: "replace", item: "sku-b", from: "sku-a" })).toBe("written");
    expect(await buy({ ev: "shop", item: "sku-b", host: "shop.example" })).toBe("written");
    expect(rowsOf()).toEqual([
      ["product.open", "sku-a", "kitchen", {}],
      ["product.replace", "sku-b", null, { from: "sku-a" }],
      ["shop.click", "sku-b", null, { host: "shop.example" }],
    ]);
  });

  it("перерисовка не удваивает: то же открытие, та же замена «было → стало» и тот же переход — одна строка; другой товар и обратная замена — свои", async () => {
    await buy({ ev: "product", item: "sku-a" }); await buy({ ev: "product", item: "sku-a" }, min(5));
    await buy({ ev: "product", item: "sku-b" });
    await buy({ ev: "replace", item: "sku-b", from: "sku-a" }); await buy({ ev: "replace", item: "sku-b", from: "sku-a" }, min(9));
    await buy({ ev: "replace", item: "sku-a", from: "sku-b" });
    await buy({ ev: "replace", item: "sku-b", from: "sku-c" });   // тот же новый товар, другой прежний — отдельная замена
    await buy({ ev: "shop", item: "sku-b", host: "shop.example" }); await buy({ ev: "shop", item: "sku-b", host: "shop.example" }, min(20));
    expect(store.rows.map((r) => [r.event, r.itemId, r.meta.from ?? null])).toEqual([
      ["product.open", "sku-a", null], ["product.open", "sku-b", null],
      ["product.replace", "sku-b", "sku-a"], ["product.replace", "sku-a", "sku-b"], ["product.replace", "sku-b", "sku-c"], ["shop.click", "sku-b", null],
    ]);
    const day = [...store.daily.values()].filter((d) => d.event === "product.open");
    expect(day.map((d) => d.n)).toEqual([2]);   // в дневной сводке тоже два открытия, а не четыре
  });

  it("автозамена (auto) — не действие покупателя: строки нет, сводка не растёт; обычная замена того же товара считается", async () => {
    expect(await buy({ ev: "replace", item: "sku-c", from: "sku-b", auto: true })).toBe("skipped");
    expect(store.rows).toHaveLength(0);
    expect([...store.daily.values()]).toEqual([]);
    expect(await buy({ ev: "replace", item: "sku-c", from: "sku-b", auto: false })).toBe("written");
    expect(await buy({ ev: "replace", item: "sku-d", from: "sku-c" })).toBe("written");
    expect(store.rows).toHaveLength(2);
  });

  it("событие без номера товара (старые данные и прямой вызов) принимается, в строке itemId пуст", async () => {
    await usageEvent("product.open", { jobId: JOB, sid: SID, channel: "buyer", at: T0 });
    await usageEvent("product.replace", { jobId: JOB, sid: SID, channel: "buyer", detail: { from: "sku-a" }, at: T0 });
    await usageEvent("shop.click", { jobId: JOB, sid: SID, channel: "buyer", detail: { host: "shop.example" }, at: T0 });
    expect(usageStats.failed).toBe(0);
    expect(rowsOf()).toEqual([["product.open", null, null, {}], ["product.replace", null, null, { from: "sku-a" }], ["shop.click", null, null, { host: "shop.example" }]]);
  });

  it("второго поля «номер товара» внутри события нет: схемы detail его не принимают (остаётся общее поле строки)", () => {
    expect(EVENTS["product.open"].safeParse({ itemId: "sku-a" }).data).toEqual({});
    expect(EVENTS["product.replace"].safeParse({ from: "sku-a", itemId: "sku-b", item: "x" }).data).toEqual({ from: "sku-a" });
    expect(EVENTS["shop.click"].safeParse({ host: "shop.example", itemId: "sku-b" }).data).toEqual({ host: "shop.example" });
  });

  describe("маяк: автозамена и режим просмотра", () => {
    type Sent = { url: string; body: Record<string, unknown> };
    type Api = { init: (o: unknown) => void; product: (i: string, room?: string) => void; replace: (i: string, f?: string, auto?: boolean) => void };
    const run = (opts: Record<string, unknown>) => {
      const sent: Sent[] = [];
      const doc = { documentElement: { lang: "ru" }, visibilityState: "visible", addEventListener: () => undefined };
      const w: Record<string, unknown> = {
        document: doc, location: { href: "https://tour.example/try/abc/tour" }, crypto: { getRandomValues: (b: Uint8Array) => b.fill(7) },
        sessionStorage: { getItem: () => null, setItem: () => undefined },
        navigator: { sendBeacon: (url: string, blob: Blob) => { sent.push({ url, body: JSON.parse((blob as unknown as { _t: string })._t) }); return true; } },
        addEventListener: () => undefined, setInterval: () => 1,
      };
      const ctx = vm.createContext({ ...w, window: w, Date, Blob: class { _t: string; constructor(p: string[]) { this._t = p.join(""); } }, URL });
      vm.runInContext(readFileSync(path.join(process.cwd(), "components/usage/beacon.js"), "utf8"), ctx);
      const api = ((w as { RemlabUsage?: Api }).RemlabUsage ?? (ctx as { RemlabUsage: Api }).RemlabUsage);
      api.init(opts);
      return { sent, api };
    };

    it("замена системой уходит с признаком auto, замена покупателя — без него; комната открытия карточки уходит", () => {
      const r = run({ job: JOB });
      r.api.product("sku-a", "kitchen");
      r.api.replace("sku-b", "sku-a");
      r.api.replace("sku-c", "sku-b", true);
      expect(r.sent.slice(1).map((s) => s.body)).toMatchObject([
        { ev: "product", item: "sku-a", room: "kitchen" }, { ev: "replace", item: "sku-b", from: "sku-a" }, { ev: "replace", item: "sku-c", from: "sku-b", auto: true },
      ]);
      expect(r.sent[2]!.body).not.toHaveProperty("auto");
    });

    it("режим просмотра (владелец, риелтор) и страница агента не шлют ни открытий, ни замен, ни переходов", () => {
      for (const o of [{ job: JOB, preview: true }, { job: JOB, agent: true, k: "K".repeat(22) }]) {
        const r = run(o);
        r.api.product("sku-a", "kitchen"); r.api.replace("sku-b", "sku-a"); r.api.replace("sku-c", "sku-b", true);
        expect(r.sent).toEqual([]);
      }
    });
  });
});

const URL = process.env.TEST_DATABASE_URL;
const P = "usgit-";
const PART = P + "p";
const JOBD = (P + "job").padEnd(22, "x");
const NOW = new Date();
const win = { from: new Date(NOW.getTime() - 7 * 86_400_000), to: new Date(NOW.getTime() + 3_600_000) };

describe.skipIf(!URL)("событие с товаром — настоящая Postgres", () => {
  let pg: postgresT.Sql;
  let dbLock: TrialDbLock | undefined;
  let HAVE = false;
  let Q: typeof import("@/lib/usage/queries");

  beforeAll(async () => {
    dbLock = await lockTrialDb(URL!);
    process.env.DATABASE_URL = URL;
    process.env.USAGE_BUYER_TRACK = "all";
    process.env.USAGE_TZ = "Europe/London";
    delete (globalThis as { __remlabUsage?: unknown }).__remlabUsage;
    const postgres = (await import("postgres")).default;
    pg = postgres(URL!, { max: 2, onnotice: () => undefined });
    const initDir = path.join(process.cwd(), "db/init");
    await pg.begin(async (tx) => {
      await tx`select pg_advisory_xact_lock(2026110999)`;
      for (const f of (await fs.readdir(initDir)).filter((x) => /^\d{3}-.*\.sql$/.test(x) && !x.startsWith("002-")).sort()) await tx.unsafe(await fs.readFile(path.join(initDir, f), "utf8"));
    });
    HAVE = await haveJobCols(pg);
    Q = await import("@/lib/usage/queries");
  }, TRIAL_DB_LOCK_WAIT_MS);

  const clean = async () => {
    await pg`delete from usage_events where job_id like ${P + "%"} or partner_id like ${P + "%"}`;
    await pg`delete from usage_daily where partner_id like ${P + "%"}`;
    await pg`delete from trial_jobs where id like ${P + "%"}`;
    await pg`delete from partners where id like ${P + "%"}`;
  };
  beforeEach(async () => {
    if (!HAVE) return;
    await clean();
    await pg`insert into partners (id, name, mode) values (${PART}, ${PART}, 'live')`;
    await pg`insert into trial_jobs (id, status, input_mime, input_bytes, partner_id, created_by_staff_id, source_channel, is_test, result_expires_at, finished_at)
      values (${JOBD}, 'done', 'image/jpeg', 1, ${PART}, null, 'lk', false, now() + interval '10 days', now())`;
  });
  afterAll(async () => {
    if (dbLock) await clean();
    await pg?.end();
    await dbLock?.release();
  });

  const buy = (b: Record<string, unknown>, at = NOW) =>
    recordBuyer(buyerIn.parse({ job: JOBD, sid: "sidsidsid12345", ev: "open", ...b }), null, at, ENV_ON);
  const at = (n: number) => new Date(NOW.getTime() + n * 1000);
  const ix = (name: string, fn: () => Promise<void>) => it(name, async (c) => { if (!HAVE) return c.skip(); await fn(); });

  ix("три события → строки с item_id; повтор перерисовки не удваивает (строки и сводка по дням); автозамена не пишется; старое без item_id принимается", async () => {
    expect(await buy({ ev: "product", item: "sku-a", room: "kitchen" })).toBe("written");
    expect(await buy({ ev: "product", item: "sku-a", room: "kitchen" }, at(30))).toBe("written");   // ответ тот же (204 наружу), строка — дубль
    expect(await buy({ ev: "replace", item: "sku-b", from: "sku-a" }, at(1))).toBe("written");
    expect(await buy({ ev: "replace", item: "sku-b", from: "sku-a" }, at(40))).toBe("written");
    expect(await buy({ ev: "shop", item: "sku-b", host: "shop.example" }, at(2))).toBe("written");
    expect(await buy({ ev: "replace", item: "sku-c", from: "sku-b", auto: true }, at(3))).toBe("skipped");
    await usageEvent("product.open", { jobId: JOBD, sid: "oldsid12345678", channel: "buyer", at: at(4) });   // как писали до номера товара
    expect(usageStats.failed).toBe(0);
    const rows = await pg`select event, item_id, room_key, meta from usage_events where job_id = ${JOBD} and event <> 'buyer.open' order by at`;
    expect(rows.map((r) => [r.event, r.item_id, r.room_key, r.meta])).toEqual([
      ["product.open", "sku-a", "kitchen", {}],
      ["product.replace", "sku-b", null, { from: "sku-a" }],
      ["shop.click", "sku-b", null, { host: "shop.example" }],
      ["product.open", null, null, {}],
    ]);
    const daily = await pg`select event, sum(n)::int as n from usage_daily where partner_id = ${PART} group by event order by event`;
    expect(daily.map((d) => [d.event, d.n])).toEqual([["product.open", 2], ["product.replace", 1], ["shop.click", 1]]);
  });

  ix("расчёт по товару: «заменили на этот» и «заменили этот на другой» — два числа; автозамена и строки без товара в нём не участвуют", async () => {
    await buy({ ev: "product", item: "sku-a" });
    await buy({ ev: "replace", item: "sku-b", from: "sku-a" }, at(1));
    await buy({ ev: "replace", item: "sku-c", from: "sku-a" }, at(2));
    await buy({ ev: "replace", item: "sku-a", from: "sku-b" }, at(3));
    await buy({ ev: "shop", item: "sku-b", host: "shop.example" }, at(4));
    await buy({ ev: "replace", item: "sku-d", from: "sku-b", auto: true }, at(5));
    await usageEvent("product.open", { jobId: JOBD, sid: "oldsid12345678", channel: "buyer", at: at(6) });
    const facts = await Q.productFacts({ partnerId: PART, test: "real" }, win);
    expect(facts.find((f) => f.itemId === "sku-a")).toEqual({ itemId: "sku-a", opens: 1, clicks: 0, replaces: 1, replacedAway: 2, hosts: [] });
    expect(facts.find((f) => f.itemId === "sku-b")).toEqual({ itemId: "sku-b", opens: 0, clicks: 1, replaces: 1, replacedAway: 1, hosts: ["shop.example"] });
    expect(facts.find((f) => f.itemId === "sku-c")).toEqual({ itemId: "sku-c", opens: 0, clicks: 0, replaces: 1, replacedAway: 0, hosts: [] });
    expect(facts.some((f) => f.itemId === "sku-d")).toBe(false);
    expect(facts.map((f) => f.itemId)).not.toContain(null);
  });
});
