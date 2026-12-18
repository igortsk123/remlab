import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import CFG from "@/lib/trial/dorabotka.json";
import {
  DORABOTKA_PRAVOK_MAX, DORABOTKA_RAMOK_MAX,
  trialDorabotkaBody, trialDorabotkaDeloIn, trialDorabotkaIn, trialDorabotkaStatus, trialDorabotkaView,
} from "@/contracts/trial-dorabotka";
import { dorabotkaPath, injectTour, nekorrektnaPath } from "@/lib/trial/tour-page";

// «Поправить рамкой» на /try (Z44, К0): контракт запроса и статуса, числа в json, пропуск ручки песочницей тура и «шов» в странице
// (пустые блоки-маркеры для К6 и К7: поведения 0, существующие маркеры целы).

const ID = "a".repeat(22);
const OTHER = "b".repeat(22);
const K = "K".repeat(22);
const box = (n: number, x1 = 1, y1 = 1, x2 = 3, y2 = 3) => ({ n, uroven: null, oblast_m: { x1, y1, x2, y2 } });
const req = (over: Record<string, unknown> = {}) => ({ k: K, baza: 1, oblasti: [box(1)], request_id: "req-00000001", ...over });
const ok = (v: unknown) => trialDorabotkaIn.safeParse(v).success;

describe("числа — один json", () => {
  it("2 правки на задание, ≤5 рамок, текста человека нет (TG 6550); числа прижатия здесь нет", () => {
    expect([CFG.pravok_max, CFG.ramok_max]).toEqual([2, 5]);
    expect([DORABOTKA_PRAVOK_MAX, DORABOTKA_RAMOK_MAX]).toEqual([2, 5]);
    expect(Object.keys(CFG).filter((k) => k.includes("tekst"))).toEqual([]);
    expect(CFG).not.toHaveProperty("prizhatie_cm");   // число прижатия — один источник: `prizhat_sm` в tools/floorplan/rules/dorabotka-sliyanie.json
    expect(CFG.ozhidanie_min_min).toBeLessThan(CFG.ozhidanie_max_min);
    // причина записана рядом с числами, как у остальных файлов правил
    for (const k of ["_why", "_why_pravok", "_why_ramok", "_why_ozhidanie", "_why_potolok"]) expect(typeof (CFG as Record<string, unknown>)[k]).toBe("string");
  });
});

describe("запрос: границы", () => {
  it("1 рамка — можно; 5 — можно; 0 и 6 — отказ", () => {
    expect(ok(req())).toBe(true);
    expect(ok(req({ oblasti: [1, 2, 3, 4, 5].map((n) => box(n)) }))).toBe(true);
    expect(ok(req({ oblasti: [] }))).toBe(false);
    expect(ok(req({ oblasti: [1, 2, 3, 4, 5, 6].map((n) => box(n)) }))).toBe(false);
  });

  it("текста человека нет: любое поле tekst (даже пустое) — отказ схемы", () => {
    expect(ok(req())).toBe(true);
    expect(ok(req({ tekst: "" }))).toBe(false);
    expect(ok(req({ tekst: "сдвинь стену" }))).toBe(false);
    expect("tekst" in trialDorabotkaIn.parse(req())).toBe(false);
  });

  it("«весь план» — область-строка; другая строка — отказ", () => {
    const v = trialDorabotkaIn.parse(req({ oblasti: [{ n: 1, uroven: "l1", oblast_m: "ves_plan" }] }));
    expect(v.oblasti[0]!.oblast_m).toBe("ves_plan");
    expect(ok(req({ oblasti: [{ n: 1, uroven: null, oblast_m: "ves" }] }))).toBe(false);
    expect(ok(req({ oblasti: [{ n: 1, uroven: null, oblast_m: "VES_PLAN" }] }))).toBe(false);
  });

  it("за контур плана — не дальше 2 м; перевёрнутые координаты, нулевая рамка, нечисла — отказ", () => {
    expect(ok(req({ oblasti: [box(1, -0.1, 1, 3, 3)] }))).toBe(true);
    expect(ok(req({ oblasti: [box(1, -2, -2, 3, 3)] }))).toBe(true);    // балкон за контуром (TG 7702)
    expect(ok(req({ oblasti: [box(1, -2.1, 1, 3, 3)] }))).toBe(false);
    expect(ok(req({ oblasti: [box(1, 1, -2.1, 3, 3)] }))).toBe(false);
    expect(ok(req({ oblasti: [box(1, 3, 1, 1, 3)] }))).toBe(false);   // x2 < x1
    expect(ok(req({ oblasti: [box(1, 1, 3, 3, 1)] }))).toBe(false);   // y2 < y1
    expect(ok(req({ oblasti: [box(1, 1, 1, 1, 3)] }))).toBe(false);   // нулевая ширина
    expect(ok(req({ oblasti: [box(1, 1, 1, 3, 1)] }))).toBe(false);   // нулевая высота
    expect(ok(req({ oblasti: [box(1, 0, 0, 1000, 1000)] }))).toBe(true);
    expect(ok(req({ oblasti: [box(1, 0, 0, 1001, 3)] }))).toBe(false);
    expect(ok(req({ oblasti: [{ n: 1, uroven: null, oblast_m: { x1: 1, y1: 1, x2: Number.NaN, y2: 3 } }] }))).toBe(false);
    expect(ok(req({ oblasti: [{ n: 1, uroven: null, oblast_m: { x1: 1, y1: 1, x2: Infinity, y2: 3 } }] }))).toBe(false);
  });

  it("номер рамки 1…5 и разный у каждой; этаж — безопасная строка или null", () => {
    expect(ok(req({ oblasti: [box(0)] }))).toBe(false);
    expect(ok(req({ oblasti: [box(6)] }))).toBe(false);
    expect(ok(req({ oblasti: [box(1.5)] }))).toBe(false);
    expect(ok(req({ oblasti: [box(1), box(1, 5, 5, 8, 8)] }))).toBe(false);
    expect(ok(req({ oblasti: [{ n: 1, uroven: "level 1<", oblast_m: box(1).oblast_m }] }))).toBe(false);
    expect(ok(req({ oblasti: [{ n: 1, uroven: "x".repeat(41), oblast_m: box(1).oblast_m }] }))).toBe(false);
    expect(ok(req({ oblasti: [{ n: 1, oblast_m: box(1).oblast_m }] }))).toBe(true);   // этаж не назван — null
  });

  it("ключ правки, версия, request_id; лишних полей нет", () => {
    expect(ok(req({ k: undefined }))).toBe(false);
    expect(ok(req({ k: "short" }))).toBe(false);
    expect(ok(req({ baza: 0 }))).toBe(false);
    expect(ok(req({ baza: undefined }))).toBe(false);
    expect(ok(req({ baza: 2.5 }))).toBe(false);
    expect(ok(req({ request_id: "short" }))).toBe(false);
    expect(ok(req({ request_id: "bad id with spaces" }))).toBe(false);
    expect(ok(req({ lishnee: 1 }))).toBe(false);
    expect(ok(req({ oblasti: [{ ...box(1), lishnee: 1 }] }))).toBe(false);
  });
});

describe("решение человека и тело ручки", () => {
  it("принять / вернуть / отменить — по request_id запроса; другое слово — отказ", () => {
    for (const delo of ["prinyat", "vernut", "otmenit"]) expect(trialDorabotkaDeloIn.safeParse({ k: K, delo, request_id: "req-00000001" }).success).toBe(true);
    expect(trialDorabotkaDeloIn.safeParse({ k: K, delo: "ostavit", request_id: "req-00000001" }).success).toBe(false);
    expect(trialDorabotkaDeloIn.safeParse({ k: K, delo: "prinyat" }).success).toBe(false);
  });

  it("тело ручки — запрос или решение, одно из двух", () => {
    expect(trialDorabotkaBody.safeParse(req()).success).toBe(true);
    expect(trialDorabotkaBody.safeParse({ k: K, delo: "vernut", request_id: "req-00000001" }).success).toBe(true);
    expect(trialDorabotkaBody.safeParse({ ...req(), delo: "vernut" }).success).toBe(false);
    expect(trialDorabotkaBody.safeParse({}).success).toBe(false);
  });
});

describe("статус для страницы", () => {
  const st = (over: Record<string, unknown> = {}) => ({ ostalos: 2, sostoyanie: "net", versiya: 1, ...over });
  it("осталось 0…2, пять состояний, лишнего нет", () => {
    for (const o of [0, 1, 2]) expect(trialDorabotkaStatus.safeParse(st({ ostalos: o })).success).toBe(true);
    expect(trialDorabotkaStatus.safeParse(st({ ostalos: 3 })).success).toBe(false);
    expect(trialDorabotkaStatus.safeParse(st({ ostalos: -1 })).success).toBe(false);
    for (const s of ["net", "ochered", "idet", "gotovo", "sboj"]) expect(trialDorabotkaStatus.safeParse(st({ sostoyanie: s })).success).toBe(true);
    expect(trialDorabotkaStatus.safeParse(st({ sostoyanie: "gotov" })).success).toBe(false);
    expect(trialDorabotkaStatus.safeParse(st({ lishnee: 1 })).success).toBe(false);
    expect(trialDorabotkaView.safeParse({ dorabotka: st() }).success).toBe(true);
    expect(trialDorabotkaView.safeParse(st()).success).toBe(false);
  });
});

// ── песочница тура ──────────────────────────────────────────────────────────────────────────────────────────────────────────────
function sandbox(id = ID) {
  const html = injectTour("<html><head></head><body></body></html>", id, 1);
  const m = html.match(/<script>([\s\S]*?)<\/script>/);
  expect(m).toBeTruthy();
  const fakeFetch = () => Promise.resolve({ passed: true });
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
  const beacons: string[] = [];
  const nav = { sendBeacon: (...a: unknown[]) => { beacons.push(String(a[0])); return true; } };
  run(win, { baseURI: "https://x.test/t/", addEventListener() {}, cookie: "" }, location, { state: null, replaceState() {} }, Resp, URL, nav, FakeStorage);
  return { fetch: win.fetch as (i: string) => Promise<{ passed?: boolean }>, beacon: nav.sendBeacon, beacons };
}

describe("песочница тура и «Поправить рамкой»", () => {
  it("адрес ручки — свой id; со своим id пропускается (с ключом агента и без — сервер решает право)", async () => {
    expect(dorabotkaPath(ID)).toBe(`/api/trial/${ID}/dorabotka`);
    const s = sandbox();
    expect((await s.fetch(dorabotkaPath(ID))).passed).toBe(true);
    expect((await s.fetch(`${dorabotkaPath(ID)}?k=${K}`)).passed).toBe(true);
  });

  it("«Планировка некорректна» (К13): адрес — свой id; чужой id и соседние пути закрыты", async () => {
    expect(nekorrektnaPath(ID)).toBe(`/api/trial/${ID}/nekorrektna`);
    const s = sandbox();
    expect((await s.fetch(nekorrektnaPath(ID))).passed).toBe(true);
    for (const u of [`${nekorrektnaPath(ID)}?k=${K}`, nekorrektnaPath(OTHER), `${nekorrektnaPath(ID)}/x`, `${nekorrektnaPath(ID)}x`, `${nekorrektnaPath(ID)}?k=short`, `${nekorrektnaPath(ID)}?k=${K}&x=1`, `https://x.test${nekorrektnaPath(OTHER)}`])
      expect((await s.fetch(u)).passed, u).toBeUndefined();
  });

  it("чужой id, соседние пути, чужой формат параметров, sendBeacon — закрыто, как было", async () => {
    const s = sandbox();
    const closed = async (u: string) => expect((await s.fetch(u)).passed, u).toBeUndefined();
    await closed(dorabotkaPath(OTHER));
    await closed(`${dorabotkaPath(OTHER)}?k=${K}`);
    await closed(`${dorabotkaPath(ID)}/x`);
    await closed(`${dorabotkaPath(ID)}x`);
    await closed(`${dorabotkaPath(ID)}?k=short`);
    await closed(`${dorabotkaPath(ID)}?k=${K}&x=1`);
    await closed(`${dorabotkaPath(ID)}?o=${"K".repeat(40)}`);
    await closed("/api/trial/dorabotka");
    await closed(`https://x.test${dorabotkaPath(OTHER)}`);
    s.beacon(dorabotkaPath(ID), "x");
    expect(s.beacons).toEqual([]);   // sendBeacon закрыт целиком
  });

  it("у другого задания пропускается его путь и не пропускается наш", async () => {
    const t = sandbox(OTHER);
    expect((await t.fetch(dorabotkaPath(OTHER))).passed).toBe(true);
    expect((await t.fetch(dorabotkaPath(ID))).passed).toBeUndefined();
  });
});

// ── «шов» в странице ────────────────────────────────────────────────────────────────────────────────────────────────────────────
const html = readFileSync("tools/scout/flat215-demo/index.html", "utf8");
const count = (s: string) => html.split(s).length - 1;
const block = (name: string) => html.slice(html.indexOf(`/* Z44 ${name} START */`) + `/* Z44 ${name} START */`.length, html.indexOf(`/* Z44 ${name} END */`));
const bare = (s: string) => s.replace(/\/\*[\s\S]*?\*\//g, "").replace(/\/\/[^\n]*/g, "").replace(/\s+/g, "");

describe("страница: шов К0 без поведения", () => {
  it("четыре блока-маркера, по одному разу, START раньше END", () => {
    for (const n of ["TABY", "RAMKI", "TABY CSS", "RAMKI CSS"]) {
      expect(count(`/* Z44 ${n} START */`), n).toBe(1);
      expect(count(`/* Z44 ${n} END */`), n).toBe(1);
      expect(html.indexOf(`/* Z44 ${n} START */`)).toBeLessThan(html.indexOf(`/* Z44 ${n} END */`));
    }
  });

  it("блоки К7 (RAMKI) и К6 (TABY) живые: крючки с поведением; рамки — `trial-dorabotka-ramki.test.ts`, табы — `trial-dorabotka-knopka.test.ts`", () => {
    expect(bare(block("RAMKI"))).toContain("functionz44RamkiInit(){");
    expect(bare(block("RAMKI"))).toContain("functionz44RamkiMount(host){");
    expect(bare(block("RAMKI CSS"))).toContain(".z44r");
    expect(bare(block("TABY"))).toContain("functionz44TabyInit(){");
  });

  it("по одному вызову каждого крючка — в инициализации сразу за `tcfInit()` и `fonStart()` (их порядок не тронут)", () => {
    expect(count("z44TabyInit();")).toBe(1);
    expect(count("z44RamkiInit();")).toBe(1);
    expect(html).toMatch(/tcfInit\(\);[^\n]*\n  fonStart\(\);[^\n]*\n  z44TabyInit\(\);[^\n]*\n  z44RamkiInit\(\);[^\n]*\n\}/);
  });

  it("существующие маркеры тестов страницы целы: по одной паре, TRED PURE и TCF PURE", () => {
    for (const n of ["TRED PURE", "TCF PURE"]) {
      expect(count(`// ${n} START`), n).toBe(1);
      expect(count(`// ${n} END`), n).toBe(1);
    }
  });
});
