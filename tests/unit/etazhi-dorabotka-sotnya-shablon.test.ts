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
function prognat(o: { search: string; path?: string; embed?: boolean; ekran?: Record<string, unknown>; api?: Otvet | "obryv"; orig?: unknown }) {
  const calls: string[] = [];
  const F = (i: unknown): Promise<unknown> => {
    const u = String(i);
    calls.push(u);
    if (u.startsWith("/api/etazhi/dorabotka")) {
      if (o.api === "obryv") return Promise.reject(new Error("net"));
      const a = o.api ?? { status: 404, body: "{}" };
      return Promise.resolve({ ok: a.status === 200, status: a.status, json: () => Promise.resolve(JSON.parse(a.body)) });
    }
    return Promise.resolve({ ok: true, body: `orig:${u}`, json: () => Promise.resolve(structuredClone(o.orig ?? {})) });
  };
  class Resp { constructor(public body: string, public init: unknown) {} }
  const win: Record<string, unknown> = { fetch: F, __TOUR_EKRAN: o.ekran ?? { dorabotka: true }, __EMBED: o.embed };
  const loc = { search: o.search, pathname: o.path ?? "/test/etazhi-sotnya-a5/t/" };
  new Function("window", "location", "URLSearchParams", "Response", rannij)(win, loc, URLSearchParams, Resp);
  return { fetch: win.fetch as (i: string) => Promise<{ body?: string }>, calls, win };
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

  // Ручные правки названий и площадей (T-20261211-nazvanie-ploshchad): сервер к туру прикладывает `pravki`, шаблон накладывает их на данные листа.
  const ДАННЫЕ = () => ({
    trial: { panels: [{ rooms: [{ id: "living", src_id: "p0-r1", name: "Гостиная", kind: "living", areaM2: 17.3 }, { id: "hall-1", src_id: "p0-r0", name: "Прихожая", kind: "hall", areaM2: 4.8 }] }] },
    apartment_rooms: [{ id: "living", kind: "living", titleRu: "Гостиная", titleEn: "Living room", name_src: "Гостиная", areaM2: 17.3 }, { id: "hall-1", kind: "hall", titleRu: "Прихожая", titleEn: "Hall", name_src: "Прихожая", areaM2: 4.8 }],
    rooms_geo: { living: { title: "Гостиная 17.3 м²", title_ru: "Гостиная 17.3 м²", title_en: "Living room 17.3 m²", w: 331 } },
    room: { title: "Гостиная 17.3 м²", title_ru: "Гостиная 17.3 м²", title_en: "Living room 17.3 m²", w: 331 },
    variants: [{ id: "v1", items: [1, 2] }],
  });
  const ПРАВКА = { komnata: "p0-r1", name: "Спальня", areaM2: 21.4, area_approx: false, area_by: "человек", bylo: { name: "Гостиная", areaM2: 17.3, area_approx: false, area_by: null } };

  it("версия, с которой страница загружена, запоминается: ответ 200 — её номер, 404 — первая, обрыв — не известна (мост тогда берёт версию при запуске)", async () => {
    const mk = async (api: Otvet | "obryv") => { const s = prognat({ search: `?p=e001&o=${KEY}`, orig: ДАННЫЕ(), api }); await s.fetch("demo-data.json"); return s.win.__etazhiVersiya; };
    expect(await mk({ status: 200, body: JSON.stringify({ ok: true, versiya: 5, pravki: [ПРАВКА] }) })).toBe(5);
    expect(await mk({ status: 200, body: JSON.stringify({ ok: true, versiya: 3 }) })).toBe(3);
    expect(await mk({ status: 404, body: "{}" })).toBe(1);
    expect(await mk("obryv")).toBeUndefined();
  });

  it("3D: правка одной площади — подпись «Гостиная 18,8 м²» (запятая), английское название прежнее; переименование — новое имя в обоих", async () => {
    const mk = async (pr: unknown) => { const s = prognat({ search: `?p=e001&o=${KEY}`, orig: ДАННЫЕ(), api: { status: 200, body: JSON.stringify({ ok: true, pravki: [pr] }) } }); return JSON.parse((await s.fetch("demo-data.json")).body!); };
    const a = await mk({ ...ПРАВКА, name: "Гостиная", areaM2: 18.8 });
    expect(a.rooms_geo.living).toMatchObject({ title_ru: "Гостиная 18,8 м²", title_en: "Living room 18.8 m²" });
    expect(a.room.title_ru).toBe("Гостиная 18,8 м²");
    const b = await mk(ПРАВКА);
    expect(b.rooms_geo.living).toMatchObject({ title_ru: "Спальня 21,4 м²", title_en: "Спальня 21.4 m²" });
  });

  it("только правки (тура нет): названия и площадь — поверх файла листа; тип, мебель, другие комнаты — как были", async () => {
    const s = prognat({ search: `?p=e001&o=${KEY}`, orig: ДАННЫЕ(), api: { status: 200, body: JSON.stringify({ ok: true, pravki: [ПРАВКА] }) } });
    const D = JSON.parse((await s.fetch("demo-data.json")).body!);
    const was = ДАННЫЕ();
    expect(D.trial.panels[0].rooms[0]).toMatchObject({ name: "Спальня", kind: "living", areaM2: 21.4, area_by: "человек" });
    expect(D.trial.panels[0].rooms[1]).toEqual(was.trial.panels[0]!.rooms[1]);
    expect(D.apartment_rooms[0]).toMatchObject({ titleRu: "Спальня", titleEn: "Спальня", name_src: "Спальня", areaM2: 21.4, kind: "living" });
    expect(D.apartment_rooms[1]).toEqual(was.apartment_rooms[1]);
    expect(D.rooms_geo.living).toMatchObject({ title_ru: "Спальня 21,4 м²", title_en: "Спальня 21.4 m²", w: 331 });
    expect(D.room.title_ru).toBe("Спальня 21,4 м²");
    expect(D.variants).toEqual(was.variants);
  });

  it("тур и правки вместе: правки ложатся на тур; обрыв при правках — файл как был", async () => {
    const tur = { ...ДАННЫЕ(), marker: "tur-2" };
    const s = prognat({ search: `?p=e001&o=${KEY}`, api: { status: 200, body: JSON.stringify({ ok: true, tur, pravki: [ПРАВКА] }) } });
    const D = JSON.parse((await s.fetch("demo-data.json")).body!);
    expect(D.marker).toBe("tur-2");
    expect(D.trial.panels[0].rooms[0].name).toBe("Спальня");
    expect((await prognat({ search: `?p=e001&o=${KEY}`, api: "obryv" }).fetch("demo-data.json")).body).toBe("orig:demo-data.json");
  });

  it("окно ✎: серверный путь — только через мост сотни; без ключа (/demo, обычный тур) — браузер; /try-редактор комнат не тронут", () => {
    expect(html).toContain("const areaServer=()=>typeof window.__etazhiRuchnaya==='function'?window.__etazhiRuchnaya:null;");
    expect(html.match(/__etazhiRuchnaya/g)!.length).toBe(2);                // мост читается в одной строке — `areaServer` (проверка и возврат)
    expect(html).toContain("const ok=await areaApply(id,areaCh?v:null,nameCh?n:null);");     // без моста — прежний путь `areaApply` (localStorage)
    expect(html).toContain("const TRE_KINDS=[['Гостиная','Living room'],['Спальня','Bedroom']");  // список имён /try — как был, в окно ✎ не попал
    expect(html.slice(html.indexOf("function areaEdit(id){"), html.indexOf("function flatPlan(){"))).not.toContain("TRE_KINDS");
  });

  it("окно ✎: название 1–60 знаков, пустое нельзя; кнопок-подсказок нет", () => {
    const okno = html.slice(html.indexOf("function areaEdit(id){"), html.indexOf("function flatPlan(){"));
    expect(okno).toContain('maxlength="60"');
    expect(okno).toContain("if(!len){");
    expect(okno).toContain("if(len>60){");
    expect(okno).not.toMatch(/Спальня|Кухня|Ванная/);                         // только поля и «Как было»
    expect(okno.match(/<button/g)).toHaveLength(2);                          // «Отмена» и «Сохранить»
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

// Окно ✎ в самом шаблоне (T-20261211-nazvanie-ploshchad/4, замечания советника, ответ 73): ключ хранилища — на лист, имя — только печатные знаки.
describe("хранилище правок и проверка имени в шаблоне", () => {
  const fn = (name: string): string => { const i = html.indexOf(`function ${name}(`); expect(i).toBeGreaterThan(0); return html.slice(i, html.indexOf("\n", i)); };
  const ключ = (search: string, pathname: string): string => new Function("location", "URLSearchParams", `${fn("areaKey")}; return areaKey();`)({ search, pathname }, URLSearchParams);

  it("ключ — на лист: два листа сотни в одном браузере не делят правки; тот же лист — тот же ключ", () => {
    const a = ключ("?p=e078-aaaa&o=K", "/test/etazhi-sotnya-a5/t/"), b = ключ("?p=e014-bbbb", "/test/etazhi-sotnya-a5/t/");
    expect(a).toBe("tourAreas:/test/etazhi-sotnya-a5/t:e078-aaaa");
    expect(b).not.toBe(a);
    expect(ключ("?p=e078-aaaa", "/test/etazhi-sotnya-a5/t/index.html")).toBe(a);   // с ключом ?o= и без — одно хранилище
    expect(ключ("", "/try/abc/tour/")).toBe("tourAreas:/try/abc/tour");           // обычный тур — по адресу страницы
    expect(ключ("", "/try/xyz/tour/")).not.toBe(ключ("", "/try/abc/tour/"));
  });

  it("прежний общий ключ больше нигде не читается и не пишется", () => {
    expect(html).not.toMatch(/(lsJson|lsPut)\('tourAreas'/);
    expect(html).not.toContain("AREA_KEY");
  });

  it("имя: управляющие знаки (перенос строки, табуляция) и невидимые знаки смены направления — отказ; обычное, с дефисом, цифрой, ё, эмодзи — можно", () => {
    const bad = new Function(`${fn("nameBad")}; return nameBad;`)() as (n: string) => boolean;
    for (const x of ["А\nБ", "А\tБ", "\u202Eмот", "А\u200Eб", "А\u2066б", "А\u2028Б", "А\u0000"]) expect(bad(x), JSON.stringify(x)).toBe(true);
    for (const x of ["Гостиная", "Спальня 2", "Кабинет-студия", "Ёлочная", "Детская 🧸"]) expect(bad(x), x).toBe(false);
  });
});
