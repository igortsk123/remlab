import { mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";

import type { TrialJobView } from "@/contracts/trial";
import type { TourAccess, TourCreds } from "@/lib/trial/buyer-gate";
import { editKeyHash } from "@/lib/trial/edit-key";
import { tourResponse } from "@/lib/trial/tour";
import { pinJobRelease, pinRelease, writeTourData } from "@/lib/trial/tour-bundle";
import { injectTour } from "@/lib/trial/tour-page";
import { BEACON_FILE, beaconJs, buyerTrackSwitch } from "@/lib/usage/tour-beacon";

// Z149-s1: маяк использования на странице тура покупателя. Главное: песочница тура режет /api/** (fetch → поддельный 403, sendBeacon → «успех» без отправки),
// поэтому маяк получает настоящие функции, взятые до подмены; страница своим кодом по-прежнему закрыта. Выкл. сбор / агент / сотрудник — страница прежняя.

const ID = "BuYeRgAtE0123456789abc";
const HTML = "<html><head></head><body>TOUR-PAGE</body></html>";

type Sent = { url: string; body: Record<string, unknown> };

/** Настоящий скрипт песочницы на заглушке окна (как tests/unit/etazhi-dorabotka-pesochnitsa.test.ts) + заглушки для маяка. */
function sandbox(usage: boolean, opts: { beacon?: boolean } = {}) {
  const html = injectTour(HTML, ID, 1, {}, {}, usage);
  const m = html.match(/<script>([\s\S]*?)<\/script>/);
  expect(m).toBeTruthy();
  const fetched: string[] = [], beaconed: Sent[] = [];
  const realFetch = (i: unknown) => { fetched.push(String(i)); return Promise.resolve({ real: true }); };
  const location = { origin: "https://x.test", href: "https://x.test/try/t/tour/", pathname: "/try/t/tour/", search: "", hash: "" };
  const store: Record<string, string> = {}, session: Record<string, string> = {};
  class FakeStorage {
    private s: Record<string, string>;
    constructor(s: Record<string, string>) { this.s = s; }
    getItem(k: string) { return this.s[k] ?? null; }
    setItem(k: string, v: string) { this.s[k] = v; }
    removeItem(k: string) { delete this.s[k]; }
    key(i: number) { return Object.keys(this.s)[i] ?? null; }
    get length() { return Object.keys(this.s).length; }
  }
  const pageBeacon = (url: string, blob: Blob) => { beaconed.push({ url, body: JSON.parse((blob as unknown as { _t: string })._t) }); return true; };
  const navigator: Record<string, unknown> = opts.beacon === false ? {} : { sendBeacon: pageBeacon };
  const listeners: Record<string, ((e: unknown) => void)[]> = {};
  const doc = { baseURI: "https://x.test/try/t/tour/", cookie: "", documentElement: { lang: "ru" }, visibilityState: "visible",
    addEventListener: (t: string, f: (e: unknown) => void) => { (listeners[t] ??= []).push(f); } };
  const win: Record<string, unknown> = { fetch: realFetch, location, document: doc, navigator, crypto: { getRandomValues: (b: Uint8Array) => b.fill(5) },
    sessionStorage: new FakeStorage(session), addEventListener: (t: string, f: (e: unknown) => void) => { (listeners[t] ??= []).push(f); },
    removeEventListener() {}, setInterval: () => 1 };
  class Resp { constructor(public body: string, public init: { status: number }) {} }
  class FakeBlob { _t: string; constructor(p: string[]) { this._t = p.join(""); } }
  const run = new Function("window", "document", "location", "history", "Response", "URL", "navigator", "Storage", "Blob", m![1]!);
  run(win, doc, location, { state: null, replaceState() {} }, Resp, URL, navigator, FakeStorage, FakeBlob);
  return {
    html, fetched, beaconed, store, session, listeners,
    pageFetch: win.fetch as (i: string) => Promise<{ real?: boolean; init?: { status: number } }>,
    pageBeacon: navigator.sendBeacon as ((u: string, d: unknown) => boolean) | undefined,
  };
}

describe("маяк на странице тура: вставка", () => {
  it("по умолчанию страница прежняя — маяка нет", () => {
    expect(injectTour(HTML, ID, 1)).not.toContain("RemlabUsage");
    expect(injectTour(HTML, ID, 1, {}, {}, false)).toBe(injectTour(HTML, ID, 1));
  });

  it("usage=true: маяк один раз, запуск с номером задания и настоящими функциями, внутри того же служебного скрипта", () => {
    const html = injectTour(HTML, ID, 1, {}, {}, true);
    expect(html.match(/w\.RemlabUsage = api/g)).toHaveLength(1);
    expect(html).toContain(`RemlabUsage.init({job:"${ID}",net:{beacon:`);
    expect(html.match(/<script>/g)).toHaveLength(1);
    expect(html.indexOf("w.RemlabUsage = api")).toBeGreaterThan(html.indexOf("window.fetch=function"));
  });

  it("выключатель сбора: пусто и пробелы — выкл.; all и список компаний — вкл.", () => {
    expect(buyerTrackSwitch({})).toBe(false);
    expect(buyerTrackSwitch({ USAGE_BUYER_TRACK: "  " })).toBe(false);
    expect(buyerTrackSwitch({ USAGE_BUYER_TRACK: "all" })).toBe(true);
    expect(buyerTrackSwitch({ USAGE_BUYER_TRACK: "c1, c2" })).toBe(true);
  });

  it("нет файла маяка — тур открывается без него, а не падает", async () => {
    vi.resetModules();
    const spy = vi.spyOn(process, "cwd").mockReturnValue("/nonexistent-z149");
    const warn = vi.spyOn(console, "warn").mockImplementation(() => {});
    try {
      const m = await import("@/lib/usage/tour-beacon");
      expect(m.beaconJs(ID)).toBe("");
      expect(warn).toHaveBeenCalledTimes(1);
    } finally { spy.mockRestore(); warn.mockRestore(); vi.resetModules(); }
  });

  it("файл маяка включён в сборку (next.config.mjs) и существует", () => {
    expect(readFileSync("next.config.mjs", "utf8")).toContain(`./${BEACON_FILE}`);
    expect(beaconJs(ID)).toContain("RemlabUsage");
  });
});

describe("маяк на странице тура: песочница", () => {
  it("маяк доходит: «открыл» уходит настоящим sendBeacon на /api/usage/buyer, без IP и без лишних полей", async () => {
    const s = sandbox(true);
    expect(s.beaconed).toHaveLength(1);
    expect(s.beaconed[0]).toMatchObject({ url: "/api/usage/buyer", body: { job: ID, ev: "open", lang: "ru" } });
    expect(String(s.beaconed[0]!.body.sid)).toMatch(/^[A-Za-z0-9_-]{8,24}$/);
    expect(Object.keys(s.beaconed[0]!.body).sort()).toEqual(["ev", "job", "lang", "sid"]);
    expect(Object.keys(s.session).some((k) => k.endsWith("rlu_sid"))).toBe(true);   // sid — в хранилище вкладки под префиксом тура
  });

  it("без sendBeacon маяк идёт настоящим fetch (до подмены); страница тем же адресом по-прежнему получает поддельный 403", async () => {
    const s = sandbox(true, { beacon: false });
    expect(s.fetched).toEqual(["/api/usage/buyer"]);
    const r = await s.pageFetch("/api/usage/buyer");
    expect(r.real).toBeUndefined();
    expect(r.init?.status).toBe(403);
    expect(s.fetched).toEqual(["/api/usage/buyer"]);      // страничный вызов до сети не дошёл
  });

  it("страница своим кодом sendBeacon на /api/usage/* не отправит: подмена отвечает «успех» и молчит", () => {
    const s = sandbox(true);
    const before = s.beaconed.length;
    expect(s.pageBeacon!("/api/usage/buyer", new Blob(["{}"]))).toBe(true);
    expect(s.beaconed).toHaveLength(before);
  });

  it("без маяка (выкл. сбор / агент / сотрудник) страница ничего не шлёт, песочница та же", async () => {
    const s = sandbox(false);
    expect(s.beaconed).toHaveLength(0);
    expect(s.fetched).toHaveLength(0);
    expect((await s.pageFetch("/api/usage/buyer")).init?.status).toBe(403);
  });

  it("клик по метке магазина на странице тура уходит только доменом (без адреса и параметров)", () => {
    const s = sandbox(true);
    const a = { getAttribute: (n: string) => ({ "data-item": "sku-9", href: "https://Shop.Example/p/1?utm=secret" })[n] ?? null };
    s.listeners.click![0]!({ target: { closest: () => a } });
    const last = s.beaconed.at(-1)!;
    expect(last.body).toMatchObject({ ev: "shop", item: "sku-9", host: "shop.example" });
    expect(JSON.stringify(s.beaconed)).not.toContain("secret");
  });
});

describe("маяк на странице тура: маршрут", () => {
  const K = "AgentKey_0123456789-ab";
  const HASH = editKeyHash(K);
  const NONE: TourCreds = { urlKey: null, cookieKey: null, worker: false };
  const view = (async () => ({ id: ID, status: "done", resultVersion: 3, bundleVersion: 3 }) as unknown as TrialJobView) as (id: string) => Promise<TrialJobView>;
  let root: string, dir: string;
  const ok: TourAccess = { keyHash: HASH, confirmed: true };
  const get = (creds: TourCreds = NONE, a: TourAccess = ok) =>
    tourResponse(ID, [], { view, dir, gate: { access: async () => a, creds, secure: true } }).then((r) => r.text());

  beforeAll(async () => {
    root = mkdtempSync(join(tmpdir(), "z149s1-"));
    const demo = join(root, "demo");
    dir = join(root, "trial");
    mkdirSync(join(demo, "lib"), { recursive: true });
    writeFileSync(join(demo, "index.html"), HTML);
    writeFileSync(join(demo, "lib", "scene.json"), JSON.stringify({ file: "scene.abc123.js" }));
    writeFileSync(join(demo, "lib", "scene.abc123.js"), "// scene");
    writeFileSync(join(demo, "rt-meshes.json"), '{"meshes":{}}');
    await pinJobRelease(ID, await pinRelease(demo, dir), dir);
    await writeTourData(ID, JSON.stringify({ trial: { id: ID } }), dir);
  });
  afterAll(() => rmSync(root, { recursive: true, force: true }));
  afterEach(() => vi.unstubAllEnvs());

  it("сбор выкл. (по умолчанию): страница покупателя без маяка — как до Z149-s1", async () => {
    vi.stubEnv("USAGE_BUYER_TRACK", "");
    expect(await get()).not.toContain("RemlabUsage");
  });

  it("сбор вкл.: покупателю (и заданию без ключа) — маяк; агенту с ключом в адресе и сотруднику «Админ» — нет", async () => {
    vi.stubEnv("USAGE_BUYER_TRACK", "all");
    expect(await get()).toContain(`RemlabUsage.init({job:"${ID}"`);
    expect(await get(NONE, { keyHash: null, confirmed: false })).toContain("RemlabUsage.init");
    expect(await get({ ...NONE, urlKey: "x".repeat(22) })).toContain("RemlabUsage.init");      // чужой ключ — тоже покупатель
    expect(await get({ ...NONE, urlKey: K })).not.toContain("RemlabUsage");                     // агент: просмотр не считаем
    expect(await get({ ...NONE, adminToken: "t".repeat(20) })).not.toContain("RemlabUsage");    // сотрудник «Админ»
  });

  it("метка кэша меняется вместе со страницей: выкл. и вкл. — разные ETag", async () => {
    vi.stubEnv("USAGE_BUYER_TRACK", "");
    const t0 = (await tourResponse(ID, [], { view, dir, gate: { access: async () => ok, creds: NONE, secure: true } })).headers.get("etag");
    vi.stubEnv("USAGE_BUYER_TRACK", "all");
    const t1 = (await tourResponse(ID, [], { view, dir, gate: { access: async () => ok, creds: NONE, secure: true } })).headers.get("etag");
    expect(t0).toBeTruthy();
    expect(t1).not.toBe(t0);
  });
});
