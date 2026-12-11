import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";

// «Доработать» на странице сотни (T-20261211-dorabotka): что делает САМ шаблон страницы тура (`tools/scout/flat215-demo/index.html`):
//  1) ранняя подмена `demo-data.json` на тур оставленной версии (`?tur=1`) — только владелец, лист, страница `/test/<имя>/`, не встройка, выключатель;
//  2) листалка не листает при открытой панели `#dsot`; скрипт кнопки грузится только по `?o=` при включённом выключателе и не во встройке.
// Подмена — настоящий код из страницы, выполненный на заглушках; остальное — по тексту страницы.
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const start = html.indexOf("<script>/* «ДОРАБОТАТЬ» НА СОТНЕ");
const rannij = html.slice(html.indexOf("(function(){", start), html.indexOf("</script>", start));

type Otvet = { status: number; body: string };
function prognat(o: { search: string; path?: string; embed?: boolean; ekran?: Record<string, unknown>; api?: Otvet | "obryv" }) {
  const calls: string[] = [];
  const F = (i: unknown): Promise<unknown> => {
    const u = String(i);
    calls.push(u);
    if (u.startsWith("/api/etazhi/dorabotka")) {
      if (o.api === "obryv") return Promise.reject(new Error("net"));
      const a = o.api ?? { status: 404, body: "{}" };
      return Promise.resolve({ ok: a.status === 200, json: () => Promise.resolve(JSON.parse(a.body)) });
    }
    return Promise.resolve({ ok: true, body: `orig:${u}` });
  };
  class Resp { constructor(public body: string, public init: unknown) {} }
  const win: Record<string, unknown> = { fetch: F, __TOUR_EKRAN: o.ekran ?? { dorabotka: true }, __EMBED: o.embed };
  const loc = { search: o.search, pathname: o.path ?? "/test/etazhi-sotnya-a5/t/" };
  new Function("window", "location", "URLSearchParams", "Response", rannij)(win, loc, URLSearchParams, Resp);
  return { fetch: win.fetch as (i: string) => Promise<{ body?: string }>, calls };
}
const KEY = "K".repeat(40);
const TUR = { ok: true, tur: { rooms_geo: [1], marker: "novaya-versiya" } };

describe("ранняя подмена данных листа (страница сотни)", () => {
  it("владелец + лист + /test/<имя>/: данные листа берутся из тура оставленной версии", async () => {
    const s = prognat({ search: `?p=e001-01942f62&o=${KEY}`, api: { status: 200, body: JSON.stringify(TUR) } });
    const r = await s.fetch("demo-data.json");
    expect(JSON.parse(r.body!)).toEqual(TUR.tur);
    expect(s.calls).toHaveLength(1);
    const q = new URL(s.calls[0]!, "https://x.test").searchParams;
    expect(Object.fromEntries(q)).toEqual({ o: KEY, stranica: "etazhi-sotnya-a5", list: "e001-01942f62", tur: "1" });
  });

  it("версия 1 (404), обрыв, пустой ответ — запрос идёт как был", async () => {
    for (const api of [{ status: 404, body: "{}" }, "obryv", { status: 200, body: "{}" }] as const) {
      const s = prognat({ search: `?p=e001&o=${KEY}`, api });
      expect((await s.fetch("demo-data.json")).body).toBe("orig:demo-data.json");
    }
  });

  it("без ключа, без листа, не на /test/, во встройке, при выключателе false — подмены нет, к ручке запросов нет", async () => {
    const dop = { status: 200, body: JSON.stringify(TUR) };
    const cases = [
      prognat({ search: "?p=e001", api: dop }),
      prognat({ search: `?o=${KEY}`, api: dop }),
      prognat({ search: `?p=e001&o=${KEY}`, path: "/try/abc/tour/", api: dop }),
      prognat({ search: `?p=e001&o=${KEY}`, embed: true, api: dop }),
      prognat({ search: `?p=e001&o=${KEY}`, ekran: { dorabotka: false }, api: dop }),
      prognat({ search: `?p=e001&o=${KEY}`, ekran: {}, api: dop }),
    ];
    for (const s of cases) {
      expect((await s.fetch("demo-data.json")).body).toBe("orig:demo-data.json");
      expect(s.calls).toEqual(["demo-data.json"]);
    }
  });

  it("чужие запросы (version.json, картинки) не трогает", async () => {
    const s = prognat({ search: `?p=e001&o=${KEY}`, api: { status: 200, body: JSON.stringify(TUR) } });
    expect((await s.fetch("version.json")).body).toBe("orig:version.json");
    expect(s.calls).toEqual(["version.json"]);
  });

  it("встаёт раньше строки, что просит demo-data.json из шапки", () => {
    expect(start).toBeGreaterThan(0);
    expect(start).toBeLessThan(html.indexOf("window.__dataP=fetch('demo-data.json')"));
  });
});

describe("листалка сотни и панель «Доработать»", () => {
  it("при открытой панели #dsot лист не листается (go, стрелки и свайп через modalOpen)", () => {
    expect(html).toContain("function modalOpen(){ return !!$('pgGrid')||!!$('dsot')||");
    expect(html).toMatch(/function go\(step\)\{\s*if\(\$\('dsot'\)\)return;/);
  });

  it("скрипт кнопки грузится только по ?o= при включённом выключателе и не во встройке", () => {
    const m = html.match(/if\(RU\.dorabotka===true&&!window\.__EMBED&&new URLSearchParams\(location\.search\)\.has\('o'\)\)\{[^}]*'dorabotka-sotni\.js'/);
    expect(m).toBeTruthy();
    expect(html.indexOf(m![0])).toBeGreaterThan(html.indexOf("window.__pager={go:go"));
  });

  it("выключатель по умолчанию не задан (RU.dorabotka берётся только из tur-ekran.json)", () => {
    expect(html).toContain("var RU=Object.assign({pager:true,sheet_beside:true,plan_zoom:true,mebel_knopka:true},window.__TOUR_EKRAN||{});");
  });
});
