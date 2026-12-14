import { runInNewContext } from "node:vm";
import { describe, expect, it } from "vitest";
import { vstavitSotnyu } from "@/tools/etazhi-stranica/inject-sotni";

// Страница сотни (T-20261211-nazvanie-ploshchad, приёмка 75, замечание P2): правки людей в браузере лежат под ключом `tourAreas`
// и не смешиваются между листами ТОЛЬКО потому, что сборка сотни ставит приставку `trial:t41-<лист>:` на все ключи localStorage.
// Тест держит это: приставка берётся из `?p=` настоящим кодом собранной страницы, а не из текста «на глаз».
const tour = "<!doctype html><html><head><title>t</title></head><body><script>/* страница */</script></body></html>";
const html = vstavitSotnyu(tour);

type Magaz = Map<string, string>;
/** Выполняет вставленную песочницу (первые два скрипта в `<head>`) на заглушках браузера для адреса `search`. */
function zapustit(search: string) {
  const scripts = [...html.matchAll(/<script>([\s\S]*?)<\/script>/g)].map((m) => m[1]!);
  const store: Magaz = new Map();
  class Storage {
    getItem(k: string) { return store.get(k) ?? null; }
    setItem(k: string, v: string) { store.set(k, String(v)); }
    removeItem(k: string) { store.delete(k); }
    key(i: number) { return [...store.keys()][i] ?? null; }
    clear() { store.clear(); }
    get length() { return store.size; }
  }
  const calls: string[] = [];
  const win: Record<string, unknown> = {};
  const ctx: Record<string, unknown> = {
    window: win, Storage, URLSearchParams, URL, Response: class { constructor(public body: string, public init: unknown) {} },
    location: { search, pathname: "/test/etazhi-sotnya-a5/t/", hash: "", origin: "https://x" },
    history: { state: null, replaceState() {} }, navigator: {}, document: { baseURI: "https://x/test/etazhi-sotnya-a5/t/" },
  };
  win.fetch = (i: unknown) => { calls.push(String(i)); return Promise.resolve({ ok: true }); };
  ctx.fetch = win.fetch;
  Object.assign(win, ctx);
  // приставка и подмена — первые два скрипта вставки (песочница тура, затем выбор листа); `window.fetch` выставляется песочницей
  const boot = scripts.find((s) => s.includes("var PRE=")) ?? "";
  const route = scripts.find((s) => s.includes("d/'+PL+'.json")) ?? "";
  runInNewContext(boot, ctx);
  runInNewContext(route, ctx);
  const ls = new Storage();
  return { ls, store, calls, win, fetch: (ctx.window as { fetch: (i: string) => Promise<unknown> }).fetch };
}

describe("страница сотни: хранилище на лист", () => {
  it("приставка — лист из ?p=; ключ `tourAreas` остаётся тем же, а в хранилище лежит под листом", () => {
    const a = zapustit("?p=e050-7a1a7504");
    a.ls.setItem("tourAreas", "A");
    expect([...a.store.keys()]).toEqual(["trial:t41-e050-7a1a7504:tourAreas"]);
    const b = zapustit("?p=e001-01942f62");
    b.ls.setItem("tourAreas", "B");
    expect([...b.store.keys()]).toEqual(["trial:t41-e001-01942f62:tourAreas"]);
    expect(a.ls.getItem("tourAreas")).toBe("A");
  });

  it("чужой лист не виден: читаются только ключи своей приставки", () => {
    const a = zapustit("?p=e050-7a1a7504");
    a.store.set("trial:t41-e001-01942f62:tourAreas", "ЧУЖОЕ");
    expect(a.ls.getItem("tourAreas")).toBeNull();
    expect(a.ls.length).toBe(0);
  });

  it("лист чистится от лишних знаков и режется до 40: через адрес в приставку ничего постороннего не попадает", () => {
    const a = zapustit("?p=" + encodeURIComponent("E05:0/../x") + "&o=1");
    a.ls.setItem("k", "1");
    expect([...a.store.keys()]).toEqual(["trial:t41-050x:k"]);
    const d = zapustit("?p=" + "a".repeat(60));
    d.ls.setItem("k", "1");
    expect([...d.store.keys()]).toEqual([`trial:t41-${"a".repeat(40)}:k`]);
  });

  it("прежней приставки тура (общей на все листы) в собранной странице нет", () => {
    expect(html).not.toContain('var PRE="trial:t41sotnyaetazhimebel01:";');
    expect(html).toContain('var PRE="trial:t41-"+PL+":";');
  });

  it("список фото комнат — из `foto/<лист>.json`, только чтение и только при включённом `gotovye_foto`", async () => {
    const a = zapustit("?p=e050-7a1a7504");
    const w = a.win as { __TOUR_EKRAN?: Record<string, boolean> };
    expect(w.__TOUR_EKRAN?.gotovye_foto).toBe(true);   // собранная страница несёт выключатель из tur-ekran.json
    w.__TOUR_EKRAN = { gotovye_foto: false };
    await a.fetch("/api/trial//photos");
    expect(a.calls.filter((c) => c.startsWith("foto/"))).toEqual([]);
    w.__TOUR_EKRAN = { gotovye_foto: true };
    await a.fetch("/api/trial//photos");
    await a.fetch("/api/trial/t41sotnyaetazhimebel01/photos?k=x");
    expect(a.calls.slice(-2)).toEqual(["foto/e050-7a1a7504.json", "foto/e050-7a1a7504.json"]);
    const n = a.calls.filter((c) => c.startsWith("foto/")).length;
    await a.fetch("/api/trial//photo");
    await (a.fetch as (i: string, o: unknown) => Promise<unknown>)("/api/trial//photos", { method: "POST" });
    expect(a.calls.filter((c) => c.startsWith("foto/")).length).toBe(n);
  });

  it("данные листа — `d/<лист>.json` вместо `demo-data.json`; прочие адреса идут как были", async () => {
    const a = zapustit("?p=e050-7a1a7504");
    await a.fetch("demo-data.json");
    await a.fetch("other.json");
    expect(a.calls.slice(-2)).toEqual(["d/e050-7a1a7504.json", "other.json"]);
  });

  it("вставка идёт один раз: нет конца песочницы или нет <head> — ошибка, а не молчаливая половина", () => {
    expect(() => vstavitSotnyu("<html><body></body></html>")).toThrow();
  });
});
