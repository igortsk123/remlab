import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import { DORABOTKA_PATHS, injectTour } from "@/lib/trial/tour-page";

// «Доработать» на странице сотни (T-20261211-dorabotka): песочница тура блокирует ЛЮБОЙ /api/*, кроме списка. Этим тестом — узкий пропуск
// двух ручек «Доработать» и только с ключом владельца в адресе; остальное закрыто, как было. Настоящий скрипт песочницы выполняется на заглушке окна.

const ID = "a".repeat(22);
const KEY = "K".repeat(40);

function sandbox() {
  const html = injectTour("<html><head></head><body></body></html>", ID, 1);
  const m = html.match(/<script>([\s\S]*?)<\/script>/);
  expect(m).toBeTruthy();
  const calls: string[] = [];
  const fakeFetch = (i: unknown) => { calls.push(String(i)); return Promise.resolve({ passed: true }); };
  const location = { origin: "https://x.test", href: "https://x.test/t/", pathname: "/t/", search: "", hash: "" };
  const win: Record<string, unknown> = { fetch: fakeFetch, location, addEventListener() {}, removeEventListener() {} };
  class Resp { constructor(public body: string, public init: { status: number }) {} }
  const store: Record<string, string> = {};
  class FakeStorage {
    getItem(k: string) { return store[k] ?? null; }
    setItem(k: string, v: string) { store[k] = v; }
    removeItem(k: string) { delete store[k]; }
    key(i: number) { return Object.keys(store)[i] ?? null; }
    get length() { return Object.keys(store).length; }
  }
  const run = new Function("window", "document", "location", "history", "Response", "URL", "navigator", "Storage", m![1]!);
  const doc = { baseURI: "https://x.test/t/", addEventListener() {}, cookie: "" };
  run(win, doc, location, { state: null, replaceState() {} }, Resp, URL, {}, FakeStorage);
  return { fetch: win.fetch as (i: string) => Promise<{ passed?: boolean; init?: { status: number } }>, calls };
}

describe("песочница тура и «Доработать»", () => {
  it("пропускает две ручки только с ключом владельца и известными параметрами", async () => {
    const s = sandbox();
    for (const p of DORABOTKA_PATHS) {
      expect((await s.fetch(`${p}?o=${KEY}&stranica=etazhi-sotnya-a5&list=e001-01942f62`)).passed).toBe(true);
    }
    expect((await s.fetch(`/api/etazhi/dorabotka?o=${KEY}&id=abc123`)).passed).toBe(true);
    expect((await s.fetch(`/api/etazhi/dorabotka?o=${KEY}&stranica=etazhi-sotnya-a5&list=e001&tur=1`)).passed).toBe(true);
  });

  it("без ключа, с чужим параметром, с другой ручкой — закрыто как было", async () => {
    const s = sandbox();
    const closed = async (u: string) => expect((await s.fetch(u)).passed).toBeUndefined();
    await closed("/api/etazhi/dorabotka");
    await closed("/api/etazhi/dorabotka?stranica=etazhi-sotnya-a5");
    await closed(`/api/etazhi/dorabotka?o=${KEY}&x=1`);
    await closed(`/api/etazhi/dorabotka?o=short`);
    await closed(`/api/etazhi/dorabotka/worker?o=${KEY}`);
    await closed(`/api/etazhi/dorabotka/plan1?o=${KEY}`);
    await closed(`/api/etazhi/dorabotka/reshenie/x?o=${KEY}`);
    await closed(`/api/trial/${"b".repeat(22)}/rebuild`);
    await closed(`https://x.test/api/etazhi/dorabotka/worker?o=${KEY}`);
  });

  it("выключатель tur-ekran.json#dorabotka записан с причиной", () => {
    const r = JSON.parse(readFileSync("tools/scout/rules/tur-ekran.json", "utf8"));
    expect(r.dorabotka).toBe(true);
    expect(String(r._dorabotka_why).length).toBeGreaterThan(30);
  });
});
