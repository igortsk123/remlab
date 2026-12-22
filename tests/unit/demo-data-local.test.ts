import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { loadDemoRaw, localDemoPath } from "@/lib/partners/demo-data";
import { buildHealth, isLocalAddress, showcaseCheck, showcasePublicCheck } from "@/lib/health";

// Витрина с диска (Z101 А4, директор 22.12): на закрытом стенде app не может запросить свой же публичный адрес, поэтому
// `/demo/…` читается файлом из DEMO_DIR (та же папка, что отдаёт Caddy); путь через Caddy в health — отдельная строка.

const VITRINA = { variants: [{ id: "set1", style: "сканди" }] };
const ENV = ["DEMO_DIR", "APP_URL", "DATABASE_URL"] as const;
let dir = "";
let saved: Record<string, string | undefined> = {};
let n = 0;
const src = () => `/demo/d${++n}.json`; // у каждого теста свой файл: кэш модуля (5 мин) не путает тесты

const okFetch = (body: unknown, status = 200) => vi.fn(async () => new Response(JSON.stringify(body), { status }));

beforeEach(() => {
  saved = Object.fromEntries(ENV.map((k) => [k, process.env[k]]));
  // временная папка убирается в afterEach (T-20261107-13)
  dir = mkdtempSync(join(process.env.REMLAB_TMP || tmpdir(), "demo-local-"));
  process.env.DEMO_DIR = dir;
  process.env.APP_URL = "https://remont-lab.online";
});

afterEach(() => {
  rmSync(dir, { recursive: true, force: true });
  for (const k of ENV) {
    if (saved[k] === undefined) delete process.env[k];
    else process.env[k] = saved[k];
  }
  vi.unstubAllGlobals();
});

describe("localDemoPath", () => {
  it("/demo/<файл> → файл в DEMO_DIR; остальное — null (только запрос)", () => {
    expect(localDemoPath("/demo/demo-data.json")).toBe(join(dir, "demo-data.json"));
    expect(localDemoPath("/demo/demo-data.json?v=2")).toBe(join(dir, "demo-data.json"));
    expect(localDemoPath("/demo/../etc/passwd")).toBeNull();
    expect(localDemoPath("/demo/%2e%2e/x.json")).toBeNull();
    expect(localDemoPath("/demo/%E0")).toBeNull();
    expect(localDemoPath("/test/x/demo-data.json")).toBeNull();
    expect(localDemoPath("https://remont-lab.online/demo/demo-data.json")).toBeNull();
    expect(localDemoPath("/demo/")).toBeNull();
  });

  it("без DEMO_DIR — /srv/demo, как в compose прода", () => {
    delete process.env.DEMO_DIR;
    expect(localDemoPath("/demo/demo-data.json")).toBe("/srv/demo/demo-data.json");
  });
});

describe("loadDemoRaw", () => {
  it("файл есть — данные с диска, запроса к себе нет", async () => {
    const s = src();
    writeFileSync(localDemoPath(s)!, JSON.stringify(VITRINA));
    const f = okFetch({ variants: [] });
    vi.stubGlobal("fetch", f);
    expect(await loadDemoRaw(s)).toEqual(VITRINA);
    expect(f).not.toHaveBeenCalled();
  });

  it("файла нет — запрос по публичному адресу, как раньше", async () => {
    const s = src();
    const f = okFetch(VITRINA);
    vi.stubGlobal("fetch", f);
    expect(await loadDemoRaw(s)).toEqual(VITRINA);
    expect(f).toHaveBeenCalledTimes(1);
    expect(String((f.mock.calls[0] as unknown[])[0])).toBe(`https://remont-lab.online${s}`);
  });

  it("файл битый — null (честное «нет данных»), запроса нет", async () => {
    const s = src();
    writeFileSync(localDemoPath(s)!, "{не json");
    const f = okFetch(VITRINA);
    vi.stubGlobal("fetch", f);
    expect(await loadDemoRaw(s)).toBeNull();
    expect(f).not.toHaveBeenCalled();
  });

  it("файл читается один раз на 5 минут (кэш), не на каждый запрос", async () => {
    const s = src();
    const p = localDemoPath(s)!;
    writeFileSync(p, JSON.stringify(VITRINA));
    const t = Date.now();
    expect(await loadDemoRaw(s, t)).toEqual(VITRINA);
    writeFileSync(p, JSON.stringify({ variants: [{ id: "new" }] }));
    expect(await loadDemoRaw(s, t + 60_000)).toEqual(VITRINA);
    expect(await loadDemoRaw(s, t + 6 * 60_000)).toEqual({ variants: [{ id: "new" }] });
  });
});

describe("health: витрина — две строки", () => {
  beforeEach(() => {
    process.env.DATABASE_URL = "postgres://x";
  });

  it("стенд: файл на диске, адрес в локальной сети — showcase ok, путь через Caddy «skipped», запросов нет", async () => {
    process.env.APP_URL = "https://192.168.0.44:8443";
    const s = src();
    writeFileSync(localDemoPath(s)!, JSON.stringify(VITRINA));
    const f = okFetch(VITRINA);
    vi.stubGlobal("fetch", f);
    expect(await showcaseCheck(s)).toBe("ok");
    expect(await showcasePublicCheck(s)).toBe("skipped");
    expect(f).not.toHaveBeenCalled();
  });

  it("прод: путь через Caddy проверяется запросом даже при файле на диске; сбой — fail, файл — ok", async () => {
    const s = src();
    writeFileSync(localDemoPath(s)!, JSON.stringify(VITRINA));
    const f = okFetch({ error: "bad gateway" }, 502);
    vi.stubGlobal("fetch", f);
    expect(await showcaseCheck(s)).toBe("ok");
    expect(await showcasePublicCheck(s)).toBe("fail");
    expect(String((f.mock.calls[0] as unknown[])[0])).toBe(`https://remont-lab.online${s}`);
  });

  it("прод: Caddy отдаёт витрину — ok", async () => {
    const s = src();
    vi.stubGlobal("fetch", okFetch(VITRINA));
    expect(await showcasePublicCheck(s)).toBe("ok");
  });

  it("без базы (локально, тесты) — обе «skipped»", async () => {
    delete process.env.DATABASE_URL;
    expect(await showcaseCheck(src())).toBe("skipped");
    expect(await showcasePublicCheck(src())).toBe("skipped");
  });

  it("сбой пути через Caddy — пометка, не 503 (как прежняя проверка витрины)", () => {
    expect(buildHealth(new Date(), { db: "ok", showcase: "ok", showcasePublic: "fail" }).ok).toBe(true);
  });

  it("isLocalAddress: локальная сеть и эта машина — да, публичные — нет", () => {
    for (const u of ["https://192.168.0.44:8443", "https://10.129.102.85:8443", "http://127.0.0.1:3000", "http://localhost:3000",
      "https://172.16.0.1", "https://172.31.255.1", "http://[::1]:3000", "https://169.254.1.1"]) expect(isLocalAddress(u), u).toBe(true);
    for (const u of ["https://remont-lab.online", "https://rem-lab.online/demo/x", "https://172.32.0.1", "https://8.8.8.8",
      "https://192.169.0.1", "не адрес"]) expect(isLocalAddress(u), u).toBe(false);
  });
});
